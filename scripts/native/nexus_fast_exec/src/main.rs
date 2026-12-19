//! nexus-fast-exec: a warm-worker execution daemon for NEXUS.
//!
//! The daemon owns a pool of persistent Python worker processes and exposes a
//! tiny length-prefixed binary protocol on an authenticated loopback TCP port.
//! It has zero external crates so it builds offline with stock `rustc`/`cargo`.
//!
//! Client request (little-endian):
//!   magic "NFX1" | token_len:u32 | token | op:u8 | timeout_ms:u64 |
//!   cwd_len:u32 | code_len:u32 | inputs_len:u32 | cmd_len:u32 |
//!   cwd | code | inputs | cmd
//!
//! Client response:
//!   magic "NFX1" | status:u8 | duration_ms:i64 | returncode:i32 |
//!   output_len:u32 | error_len:u32 | output | error
//!
//! Worker request/response frames are the same shape without the magic/token;
//! because the daemon enforces the wall-clock timeout by killing a hung worker,
//! a worker can never outlive its lease.
//!
//! Ops: 0 = run (`solve(input_data)`), 1 = run_code, 2 = run_command.
//! `timeout_ms == 0` means unlimited: the daemon waits without a deadline.

use std::env;
use std::io::{self, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, SyncSender};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const CLIENT_MAGIC: &[u8; 4] = b"NFX1";
const MAX_FIELD_BYTES: u64 = 1 << 30; // protocol integrity cap per field (1 GiB)
const MAX_TOKEN_BYTES: usize = 4096;
const MAX_WORKERS: usize = 512;
const SOCKET_IO_TIMEOUT: Duration = Duration::from_secs(30);
const MAX_ACTIVE_CLIENTS_FLOOR: usize = 16;
const MAX_ACTIVE_CLIENTS_CEIL: usize = 128;

const STATUS_ERROR: u8 = 1;
const STATUS_TIMEOUT: u8 = 2;
const STATUS_UNAUTHORIZED: u8 = 3;

struct Config {
    workers: usize,
    python: String,
    worker_script: String,
    token: Vec<u8>,
    max_requests: u64,
}

#[derive(Clone)]
struct WorkerConfig {
    python: String,
    worker_script: String,
    max_requests: u64,
}

struct ClientRequest {
    op: u8,
    timeout_ms: u64,
    cwd: Vec<u8>,
    code: Vec<u8>,
    inputs: Vec<u8>,
    cmd: Vec<u8>,
}

struct WorkerResponse {
    status: u8,
    duration_ms: u64,
    returncode: i32,
    output: Vec<u8>,
    error: Vec<u8>,
}

enum WorkerReply {
    Response(WorkerResponse),
    Dead,
}

struct Worker {
    child: Child,
    stdin: ChildStdin,
    rx: Receiver<WorkerReply>,
    served: u64,
    max_requests: u64,
}

impl Worker {
    fn send_request(&mut self, req: &ClientRequest) -> io::Result<()> {
        let cwd_len = u32::try_from(req.cwd.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "cwd too large"))?;
        let code_len = u32::try_from(req.code.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "code too large"))?;
        let inputs_len = u32::try_from(req.inputs.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "inputs too large"))?;
        let cmd_len = u32::try_from(req.cmd.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "cmd too large"))?;

        let mut header = [0u8; 25];
        header[0] = req.op;
        header[1..9].copy_from_slice(&req.timeout_ms.to_le_bytes());
        header[9..13].copy_from_slice(&cwd_len.to_le_bytes());
        header[13..17].copy_from_slice(&code_len.to_le_bytes());
        header[17..21].copy_from_slice(&inputs_len.to_le_bytes());
        header[21..25].copy_from_slice(&cmd_len.to_le_bytes());

        self.stdin.write_all(&header)?;
        self.stdin.write_all(&req.cwd)?;
        self.stdin.write_all(&req.code)?;
        self.stdin.write_all(&req.inputs)?;
        self.stdin.write_all(&req.cmd)?;
        self.stdin.flush()
    }

    fn wait_reply(&self, timeout_ms: u64) -> Result<WorkerReply, RecvTimeoutError> {
        if timeout_ms == 0 {
            self.rx.recv().map_err(|_| RecvTimeoutError::Disconnected)
        } else {
            self.rx
                .recv_timeout(Duration::from_millis(timeout_ms))
                .map_err(|err| match err {
                    RecvTimeoutError::Timeout => RecvTimeoutError::Timeout,
                    RecvTimeoutError::Disconnected => RecvTimeoutError::Disconnected,
                })
        }
    }

    fn shutdown(mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct Pool {
    tx: SyncSender<Worker>,
    rx: Mutex<Receiver<Worker>>,
    cfg: WorkerConfig,
    target: usize,
    live: AtomicUsize,
}

impl Pool {
    fn new(cfg: WorkerConfig, target: usize) -> io::Result<Self> {
        let target = target.max(1);
        let (tx, rx) = mpsc::sync_channel(target);
        let pool = Pool {
            tx,
            rx: Mutex::new(rx),
            cfg,
            target,
            live: AtomicUsize::new(0),
        };
        for index in 0..pool.target {
            let worker = pool.spawn_tracked().map_err(|err| {
                io::Error::new(
                    err.kind(),
                    format!("failed to start worker {index}: {err}"),
                )
            })?;
            pool.tx
                .send(worker)
                .map_err(|_| io::Error::new(io::ErrorKind::Other, "pool channel closed"))?;
        }
        Ok(pool)
    }

    fn spawn_tracked(&self) -> io::Result<Worker> {
        let worker = spawn_worker(&self.cfg)?;
        self.live.fetch_add(1, Ordering::SeqCst);
        Ok(worker)
    }

    fn acquire(&self) -> Option<Worker> {
        let wait_started = Instant::now();
        loop {
            let poll = {
                let rx = self.rx.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
                rx.try_recv()
            };
            match poll {
                Ok(worker) => return Some(worker),
                Err(mpsc::TryRecvError::Disconnected) => return self.spawn_tracked().ok(),
                Err(mpsc::TryRecvError::Empty) => {
                    if wait_started.elapsed() >= Duration::from_secs(2)
                        && self.live.load(Ordering::SeqCst) < self.target
                    {
                        if let Ok(worker) = self.spawn_tracked() {
                            return Some(worker);
                        }
                    }
                    thread::sleep(Duration::from_millis(5));
                }
            }
        }
    }

    fn release(&self, worker: Worker) {
        if let Err(mpsc::SendError(worker)) = self.tx.send(worker) {
            worker.shutdown();
        }
    }

    fn replace(&self, dead: Worker) -> Option<Worker> {
        dead.shutdown();
        self.live.fetch_sub(1, Ordering::SeqCst);
        match self.spawn_tracked() {
            Ok(worker) => Some(worker),
            Err(err) => {
                eprintln!("nexus-fast-exec: failed to respawn worker: {err}");
                None
            }
        }
    }
}

fn spawn_worker(cfg: &WorkerConfig) -> io::Result<Worker> {
    let mut child = Command::new(&cfg.python)
        .arg("-B")
        .arg("-u")
        .arg(&cfg.worker_script)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .env("PYTHONIOENCODING", "utf-8")
        .spawn()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "worker stdin unavailable"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "worker stdout unavailable"))?;
    let (tx, rx) = mpsc::channel::<WorkerReply>();
    thread::spawn(move || {
        let mut reader = BufReader::new(stdout);
        loop {
            match read_worker_response(&mut reader) {
                Ok(response) => {
                    if tx.send(WorkerReply::Response(response)).is_err() {
                        break;
                    }
                }
                Err(_) => {
                    let _ = tx.send(WorkerReply::Dead);
                    break;
                }
            }
        }
    });
    Ok(Worker {
        child,
        stdin,
        rx,
        served: 0,
        max_requests: cfg.max_requests,
    })
}

fn read_u8<R: Read>(reader: &mut R) -> io::Result<u8> {
    let mut buf = [0u8; 1];
    reader.read_exact(&mut buf)?;
    Ok(buf[0])
}

fn read_u32<R: Read>(reader: &mut R) -> io::Result<u32> {
    let mut buf = [0u8; 4];
    reader.read_exact(&mut buf)?;
    Ok(u32::from_le_bytes(buf))
}

fn read_u64<R: Read>(reader: &mut R) -> io::Result<u64> {
    let mut buf = [0u8; 8];
    reader.read_exact(&mut buf)?;
    Ok(u64::from_le_bytes(buf))
}

fn read_i32<R: Read>(reader: &mut R) -> io::Result<i32> {
    let mut buf = [0u8; 4];
    reader.read_exact(&mut buf)?;
    Ok(i32::from_le_bytes(buf))
}

fn read_field<R: Read>(reader: &mut R, len: u32) -> io::Result<Vec<u8>> {
    let len = len as usize;
    if len as u64 > MAX_FIELD_BYTES {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "field exceeds protocol limit",
        ));
    }
    let mut buf = vec![0u8; len];
    reader.read_exact(&mut buf)?;
    Ok(buf)
}

fn read_worker_response<R: Read>(reader: &mut R) -> io::Result<WorkerResponse> {
    let status = read_u8(reader)?;
    let duration_ms = read_u64(reader)?;
    let returncode = read_i32(reader)?;
    let output_len = read_u32(reader)?;
    let error_len = read_u32(reader)?;
    let output = read_field(reader, output_len)?;
    let error = read_field(reader, error_len)?;
    Ok(WorkerResponse {
        status,
        duration_ms,
        returncode,
        output,
        error,
    })
}

fn token_matches(provided: &[u8], expected: &[u8]) -> bool {
    if provided.len() != expected.len() {
        return false;
    }
    let mut diff = 0u8;
    for (a, b) in provided.iter().zip(expected.iter()) {
        diff |= a ^ b;
    }
    diff == 0
}

fn write_client_response(
    stream: &mut TcpStream,
    status: u8,
    duration_ms: u64,
    returncode: i32,
    output: &[u8],
    error: &[u8],
) -> io::Result<()> {
    if output.len() as u64 > MAX_FIELD_BYTES || error.len() as u64 > MAX_FIELD_BYTES {
        return write_client_response(
            stream,
            STATUS_ERROR,
            duration_ms,
            -1,
            b"",
            b"response exceeds protocol field limit",
        );
    }
    let mut header = Vec::with_capacity(25);
    header.extend_from_slice(CLIENT_MAGIC);
    header.push(status);
    header.extend_from_slice(&(duration_ms as i64).to_le_bytes());
    header.extend_from_slice(&returncode.to_le_bytes());
    header.extend_from_slice(&(output.len() as u32).to_le_bytes());
    header.extend_from_slice(&(error.len() as u32).to_le_bytes());
    stream.write_all(&header)?;
    stream.write_all(output)?;
    stream.write_all(error)?;
    stream.flush()
}

fn read_client_request(
    stream: &mut TcpStream,
    expected_token: &[u8],
) -> io::Result<Option<ClientRequest>> {
    let mut magic = [0u8; 4];
    match stream.read_exact(&mut magic) {
        Ok(()) => {}
        Err(err) if err.kind() == io::ErrorKind::UnexpectedEof => return Ok(None),
        Err(err) => return Err(err),
    }
    if &magic != CLIENT_MAGIC {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "bad client magic",
        ));
    }
    let token_len = read_u32(stream)? as usize;
    if token_len == 0 || token_len > MAX_TOKEN_BYTES {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "bad token length",
        ));
    }
    let token = read_field(stream, token_len as u32)?;
    if !token_matches(&token, expected_token) {
        write_client_response(
            stream,
            STATUS_UNAUTHORIZED,
            0,
            -1,
            b"",
            b"unauthorized",
        )?;
        return Ok(None);
    }
    let op = read_u8(stream)?;
    let timeout_ms = read_u64(stream)?;
    let cwd_len = read_u32(stream)?;
    let code_len = read_u32(stream)?;
    let inputs_len = read_u32(stream)?;
    let cmd_len = read_u32(stream)?;
    let cwd = read_field(stream, cwd_len)?;
    let code = read_field(stream, code_len)?;
    let inputs = read_field(stream, inputs_len)?;
    let cmd = read_field(stream, cmd_len)?;
    Ok(Some(ClientRequest {
        op,
        timeout_ms,
        cwd,
        code,
        inputs,
        cmd,
    }))
}

fn elapsed_ms(started: Instant) -> u64 {
    started.elapsed().as_millis().min(u64::MAX as u128) as u64
}

fn execute(pool: &Pool, req: &ClientRequest) -> (u8, u64, i32, Vec<u8>, Vec<u8>) {
    let started = Instant::now();
    if req.op > 2 {
        return (
            STATUS_ERROR,
            elapsed_ms(started),
            -1,
            Vec::new(),
            format!("unknown op {}", req.op).into_bytes(),
        );
    }
    let Some(mut worker) = pool.acquire() else {
        return (
            STATUS_ERROR,
            elapsed_ms(started),
            -1,
            Vec::new(),
            b"no worker available".to_vec(),
        );
    };
    if worker.max_requests > 0 && worker.served >= worker.max_requests {
        match pool.replace(worker) {
            Some(fresh) => worker = fresh,
            None => {
                return (
                    STATUS_ERROR,
                    elapsed_ms(started),
                    -1,
                    Vec::new(),
                    b"failed to recycle worker".to_vec(),
                )
            }
        }
    }
    if let Err(err) = worker.send_request(req) {
        let message = format!("worker write failed: {err}").into_bytes();
        if let Some(fresh) = pool.replace(worker) {
            pool.release(fresh);
        }
        return (STATUS_ERROR, elapsed_ms(started), -1, Vec::new(), message);
    }
    worker.served += 1;
    match worker.wait_reply(req.timeout_ms) {
        Ok(WorkerReply::Response(response)) => {
            if worker.max_requests > 0 && worker.served >= worker.max_requests {
                if let Some(fresh) = pool.replace(worker) {
                    pool.release(fresh);
                }
            } else {
                pool.release(worker);
            }
            (
                response.status,
                response.duration_ms,
                response.returncode,
                response.output,
                response.error,
            )
        }
        Ok(WorkerReply::Dead) => {
            if let Some(fresh) = pool.replace(worker) {
                pool.release(fresh);
            }
            (
                STATUS_ERROR,
                elapsed_ms(started),
                -1,
                Vec::new(),
                b"worker exited unexpectedly".to_vec(),
            )
        }
        Err(RecvTimeoutError::Timeout) => {
            if let Some(fresh) = pool.replace(worker) {
                pool.release(fresh);
            }
            (
                STATUS_TIMEOUT,
                elapsed_ms(started),
                -1,
                Vec::new(),
                format!("worker exceeded {} ms timeout", req.timeout_ms).into_bytes(),
            )
        }
        Err(RecvTimeoutError::Disconnected) => {
            if let Some(fresh) = pool.replace(worker) {
                pool.release(fresh);
            }
            (
                STATUS_ERROR,
                elapsed_ms(started),
                -1,
                Vec::new(),
                b"worker disappeared".to_vec(),
            )
        }
    }
}

fn handle_client(mut stream: TcpStream, pool: Arc<Pool>, token: Arc<Vec<u8>>) {
    let _ = stream.set_nodelay(true);
    let _ = stream.set_read_timeout(Some(SOCKET_IO_TIMEOUT));
    let _ = stream.set_write_timeout(Some(SOCKET_IO_TIMEOUT));
    match read_client_request(&mut stream, &token) {
        Ok(Some(req)) => {
            let (status, duration_ms, returncode, output, error) = execute(&pool, &req);
            let _ = write_client_response(
                &mut stream,
                status,
                duration_ms,
                returncode,
                &output,
                &error,
            );
        }
        Ok(None) => {}
        Err(err) => {
            let message = format!("protocol error: {err}");
            let _ = write_client_response(
                &mut stream,
                STATUS_ERROR,
                0,
                -1,
                b"",
                message.as_bytes(),
            );
        }
    }
}

fn next_value(args: &mut impl Iterator<Item = String>, flag: &str) -> Result<String, String> {
    args.next()
        .ok_or_else(|| format!("{flag} requires a value"))
}

fn print_help() {
    println!(
        "nexus-fast-exec --workers N --python PATH --worker PATH --token TOKEN [--max-requests N]\n\
         timeout_ms == 0 means unlimited."
    );
}

fn parse_args() -> Result<Config, String> {
    let mut workers: Option<usize> = None;
    let mut python = "python".to_string();
    let mut worker_script = String::new();
    let mut token = String::new();
    let mut max_requests: u64 = 0;
    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--workers" => {
                let raw = next_value(&mut args, "--workers")?;
                workers = Some(
                    raw.parse::<usize>()
                        .map_err(|_| "--workers must be a non-negative integer".to_string())?,
                );
            }
            "--python" => python = next_value(&mut args, "--python")?,
            "--worker" => worker_script = next_value(&mut args, "--worker")?,
            "--token" => token = next_value(&mut args, "--token")?,
            "--max-requests" => {
                let raw = next_value(&mut args, "--max-requests")?;
                max_requests = raw
                    .parse::<u64>()
                    .map_err(|_| "--max-requests must be a non-negative integer".to_string())?;
            }
            "--help" | "-h" => {
                print_help();
                std::process::exit(0);
            }
            other => return Err(format!("unknown argument: {other}")),
        }
    }

    if worker_script.is_empty() {
        return Err("--worker is required".to_string());
    }
    if token.is_empty() {
        return Err("--token is required".to_string());
    }
    let default_workers = thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(2)
        .clamp(2, 8);
    let workers = workers
        .map(|n| if n == 0 { default_workers } else { n.min(MAX_WORKERS) })
        .unwrap_or(default_workers);
    Ok(Config {
        workers,
        python,
        worker_script,
        token: token.into_bytes(),
        max_requests,
    })
}

fn main() {
    let config = match parse_args() {
        Ok(config) => config,
        Err(err) => {
            eprintln!("nexus-fast-exec: {err}");
            std::process::exit(2);
        }
    };
    let worker_config = WorkerConfig {
        python: config.python,
        worker_script: config.worker_script,
        max_requests: config.max_requests,
    };
    let pool = match Pool::new(worker_config, config.workers) {
        Ok(pool) => Arc::new(pool),
        Err(err) => {
            eprintln!("nexus-fast-exec: {err}");
            std::process::exit(1);
        }
    };
    let listener = match TcpListener::bind(("127.0.0.1", 0)) {
        Ok(listener) => listener,
        Err(err) => {
            eprintln!("nexus-fast-exec: bind failed: {err}");
            std::process::exit(1);
        }
    };
    let port = match listener.local_addr() {
        Ok(addr) => addr.port(),
        Err(err) => {
            eprintln!("nexus-fast-exec: local_addr failed: {err}");
            std::process::exit(1);
        }
    };
    println!("NEXUS_FAST_EXEC_READY {port}");
    if let Err(err) = io::stdout().flush() {
        eprintln!("nexus-fast-exec: failed to announce readiness: {err}");
        std::process::exit(1);
    }
    let token = Arc::new(config.token);
    let max_clients = config
        .workers
        .saturating_mul(8)
        .clamp(MAX_ACTIVE_CLIENTS_FLOOR, MAX_ACTIVE_CLIENTS_CEIL);
    let active_clients = Arc::new(AtomicUsize::new(0));
    for incoming in listener.incoming() {
        match incoming {
            Ok(mut stream) => {
                let current = active_clients.fetch_add(1, Ordering::SeqCst);
                if current >= max_clients {
                    active_clients.fetch_sub(1, Ordering::SeqCst);
                    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
                    let _ = write_client_response(
                        &mut stream,
                        STATUS_ERROR,
                        0,
                        -1,
                        b"",
                        b"daemon busy: too many active connections",
                    );
                    continue;
                }
                let pool = Arc::clone(&pool);
                let token = Arc::clone(&token);
                let counter = Arc::clone(&active_clients);
                thread::spawn(move || {
                    struct Guard(Arc<AtomicUsize>);
                    impl Drop for Guard {
                        fn drop(&mut self) {
                            self.0.fetch_sub(1, Ordering::SeqCst);
                        }
                    }
                    let _guard = Guard(counter);
                    handle_client(stream, pool, token);
                });
            }
            Err(err) => eprintln!("nexus-fast-exec: accept failed: {err}"),
        }
    }
}
