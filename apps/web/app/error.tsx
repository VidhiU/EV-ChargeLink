"use client";

export default function ErrorMessage({ reset }: { reset: () => void }) {
  return (
    <main className="sign-in-page">
      <section className="sign-in-panel">
        <h1>ChargeLink is unavailable</h1>
        <p className="muted">The workspace couldn’t load. Try again in a moment.</p>
        <button className="primary" type="button" onClick={reset}>Try again</button>
      </section>
    </main>
  );
}
