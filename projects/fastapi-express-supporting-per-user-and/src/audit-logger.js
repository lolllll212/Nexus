/**
 * Sidecar Audit Logger for Rate Limiter
 * Logs all rate limit decisions for compliance and debugging
 */

import { createWriteStream } from 'node:fs';
import { resolve } from 'node:path';

const LOG_LEVELS = {
  DEBUG: 0,
  INFO: 1,
  WARN: 2,
  ERROR: 3
};

class AuditLogger {
  constructor(options = {}) {
    this.level = options.level ?? LOG_LEVELS.INFO;
    this.logFile = options.logFile ?? resolve(process.cwd(), 'audit.log');
    this.consoleOutput = options.consoleOutput ?? true;
    this.jsonFormat = options.jsonFormat ?? true;
    this.stream = null;
    this.buffer = [];
    this.flushInterval = options.flushInterval ?? 5000;
    this.maxBufferSize = options.maxBufferSize ?? 100;
    
    this.initStream();
    this.startFlushTimer();
  }

  initStream() {
    try {
      this.stream = createWriteStream(this.logFile, { flags: 'a' });
      this.stream.on('error', (err) => {
        console.error('Audit logger stream error:', err);
      });
    } catch (err) {
      console.error('Failed to initialize audit log stream:', err);
    }
  }

  startFlushTimer() {
    this.flushTimer = setInterval(() => this.flush(), this.flushInterval);
    this.flushTimer.unref();
  }

  formatEntry(level, message, meta = {}) {
    const entry = {
      timestamp: new Date().toISOString(),
      level: Object.keys(LOG_LEVELS).find(k => LOG_LEVELS[k] === level) || 'UNKNOWN',
      message,
      ...meta
    };
    return this.jsonFormat ? JSON.stringify(entry) : `${entry.timestamp} [${entry.level}] ${message} ${JSON.stringify(meta)}`;
  }

  log(level, message, meta = {}) {
    if (level < this.level) return;
    
    const formatted = this.formatEntry(level, message, meta);
    this.buffer.push(formatted);
    
    if (this.consoleOutput) {
      console.log(formatted);
    }
    
    if (this.buffer.length >= this.maxBufferSize) {
      this.flush();
    }
  }

  debug(message, meta) { this.log(LOG_LEVELS.DEBUG, message, meta); }
  info(message, meta) { this.log(LOG_LEVELS.INFO, message, meta); }
  warn(message, meta) { this.log(LOG_LEVELS.WARN, message, meta); }
  error(message, meta) { this.log(LOG_LEVELS.ERROR, message, meta); }

  // Rate limiter specific audit methods
  logRateLimitCheck(key, allowed, remaining, limit, retryAfter, meta = {}) {
    this.info('Rate limit check', {
      event: 'rate_limit_check',
      key,
      allowed,
      remaining,
      limit,
      retryAfter,
      ...meta
    });
  }

  logRateLimitExceeded(key, limit, retryAfter, meta = {}) {
    this.warn('Rate limit exceeded', {
      event: 'rate_limit_exceeded',
      key,
      limit,
      retryAfter,
      ...meta
    });
  }

  logConfigChange(key, oldConfig, newConfig, meta = {}) {
    this.info('Rate limit config changed', {
      event: 'config_change',
      key,
      oldConfig,
      newConfig,
      ...meta
    });
  }

  logRedisConnection(status, meta = {}) {
    const level = status === 'connected' ? LOG_LEVELS.INFO : LOG_LEVELS.ERROR;
    this.log(level, `Redis ${status}`, {
      event: 'redis_connection',
      status,
      ...meta
    });
  }

  flush() {
    if (this.buffer.length === 0 || !this.stream) return;
    
    const data = this.buffer.join('\n') + '\n';
    this.buffer = [];
    
    this.stream.write(data, (err) => {
      if (err) {
        console.error('Audit log write error:', err);
        // Re-buffer on failure
        this.buffer.unshift(...data.split('\n').filter(Boolean));
      }
    });
  }

  async close() {
    if (this.flushTimer) {
      clearInterval(this.flushTimer);
    }
    this.flush();
    
    return new Promise((resolve) => {
      if (this.stream) {
        this.stream.end(() => resolve());
      } else {
        resolve();
      }
    });
  }
}

export function createAuditLogger(options) {
  return new AuditLogger(options);
}

export { AuditLogger, LOG_LEVELS };