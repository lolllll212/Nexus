import { FormEvent, useMemo, useState } from 'react';

type Task = { id: number; title: string; done: boolean };

const starterTasks: Task[] = [
  { id: 1, title: 'Define the first real user workflow', done: true },
  { id: 2, title: 'Replace starter data with an API', done: false },
  { id: 3, title: 'Add empty, loading, and error states', done: false },
];

export default function App() {
  const [tasks, setTasks] = useState(starterTasks);
  const [draft, setDraft] = useState('');
  const done = useMemo(() => tasks.filter((task) => task.done).length, [tasks]);

  function addTask(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim()) return;
    setTasks((current) => [...current, { id: Date.now(), title: draft.trim(), done: false }]);
    setDraft('');
  }

  return (
    <main className="shell">
      <section className="hero">
        <p className="eyebrow">Nexus starter</p>
        <h1>Execution Complete</h1>
        <p>Step 1: Backend Route Implementation (app/main.py) Set up an asynchronous streaming endpoint using FastAPI&#39;s StreamingResponse. This route will serve as the orchestrator that streams tokens dynamically from your hybrid model layer to the frontend. python import asyncio from fast…</p>
        <div className="progress"><span style={{ width: `${tasks.length ? (done / tasks.length) * 100 : 0}%` }} /></div>
        <p className="muted" aria-live="polite">{done} of {tasks.length} starter tasks complete</p>
      </section>
      <section className="card">
        <form onSubmit={addTask} className="task-form">
          <label className="sr-only" htmlFor="new-starter-task">New starter task</label>
          <input id="new-starter-task" value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="Add the next build task" />
          <button type="submit">Add</button>
        </form>
        <ul className="tasks">
          {tasks.map((task) => (
            <li key={task.id}>
              <input id={`starter-task-${task.id}`} type="checkbox" checked={task.done} aria-label={`Mark ${task.title} as ${task.done ? 'open' : 'done'}`} onChange={() => setTasks((current) => current.map((item) => item.id === task.id ? { ...item, done: !item.done } : item))} /> <label htmlFor={`starter-task-${task.id}`} className={task.done ? 'done' : ''}>{task.title}</label>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
