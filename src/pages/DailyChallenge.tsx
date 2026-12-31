import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, type ChallengeSolution, type DailyChallenge } from "../lib/api";
import { actionClass, secondaryClass, DailyJourney } from "../components/DailyJourney";

function displayDate(date: string) {
  return new Date(date).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function DailyChallengePage() {
  const [game, setGame] = useState<DailyChallenge>();
  const [answer, setAnswer] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmFinish, setConfirmFinish] = useState(false);
  const [selected, setSelected] = useState<number>();
  const weighted = game?.scoring === "per-answer";
  const current = weighted ? selected ?? game?.question?.level : game?.question?.level;
  const question = weighted ? game?.questions.find(q => q.level === current) : game?.question;
  function choose(level: number) {
    setSelected(level);
    setAnswer("");
    setMessage("");
    setConfirmFinish(false);
  }
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!busy && question && game?.feedback) input.current?.focus();
  }, [busy, question, game]);

  const load = useCallback(() => {
    setError("");
    void api.dailyChallenge().then(next => { setSelected(undefined); setGame(next); }).catch(reason => {
      setError(reason instanceof Error ? reason.message : "Could not load the challenge.");
    });
  }, []);
  useEffect(load, [load]);

  async function send(action: "answer" | "skip" | "finish") {
    if (!game || !question || busy || (action === "answer" && !answer.trim())) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const next = await api.dailyChallenge({ date: game.date, questionId: question.id,
        action, ...(action === "answer" ? { answer } : {}) });
      setGame(next);
      setAnswer("");
      setConfirmFinish(false);
      if (weighted) setSelected(question.level);
      const closed = weighted ? !next.questions.some(q => q.id === question.id) : next.question?.id !== question.id;
      if (action === "finish") setMessage("Level finished. Your points are saved.");
      else if (action === "skip") setMessage("Level skipped. No points awarded.");
      else if (next.feedback === "incorrect") setMessage("Not quite. Try another answer.");
      else if (next.feedback === "duplicate") setMessage("You already have that answer.");
      else setMessage(closed ? "Level completed!" : "Correct. Keep going.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save your answer.");
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send("answer");
  }

  if (!game) return <section className="mx-auto max-w-lg space-y-3 p-5 text-center">
    <p role={error ? "alert" : "status"}>{error || "Loading today's challenge."}</p>
    {error && <button className={secondaryClass} onClick={load}>Try again</button>}
  </section>;

  const pool = question?.mode === "pool";

  const solutionCard = (solution: ChallengeSolution, played?: string) => {
    const index = solution.level;
    const level = game.levels[index];
    const missed = solution.answers.filter(name => !solution.found.includes(name));
    const sources = Array.from(new Set([solution.source, ...(solution.sources ?? []).map(s => s.url)]));
    return <article key={index} className="space-y-2 rounded-2xl border border-slate-200 p-4">
      <div className="flex flex-wrap justify-between gap-1 text-sm font-black">
        <span>{level.title} · {solution.found.length}/{solution.answers.length} found</span>
        {played ? <time dateTime={played}>{displayDate(played)}</time> :
          <span>{level.earned} {level.earned === 1 ? "pt" : "pts"}</span>}
      </div>
      <div>
        <h3 className="text-balance text-lg font-black leading-snug">{solution.prompt}</h3>
        {solution.scopeNote && <p className="mt-1 text-sm text-slate-600">{solution.scopeNote}</p>}
      </div>
      {solution.found.length > 0 && <p className="text-sm text-emerald-800"><strong>Found</strong> · {solution.found.join(", ")}</p>}
      {missed.length > 0 && <p className="text-sm"><strong>Missed</strong> · {missed.join(", ")}</p>}
      <details className="text-sm text-slate-600">
        <summary className="cursor-pointer font-bold">{solution.explanation ? "Explanation and sources" : "Sources"}</summary>
        {solution.explanation && <p className="mt-2 whitespace-pre-line">{solution.explanation}</p>}
        <div className="mt-2 flex flex-wrap gap-3">{sources.map((url, i) =>
          <a key={url} className="font-bold underline saints-focus" href={url} target="_blank" rel="noreferrer">Source {i + 1}</a>)}</div>
      </details>
    </article>;
  };
  const results = game.solutions?.filter(solution => game.completed || !weighted || solution.level === current)
    .map(solution => solutionCard(solution));
  return <section className="mx-auto max-w-lg space-y-3 rounded-3xl bg-white p-4 text-slate-950 shadow-xl">
    <header className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <h1 className="text-2xl font-black tracking-tight">Name as Many</h1>
        <time dateTime={game.date} className="text-sm font-semibold text-slate-500">
          {displayDate(game.date)}
        </time>
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-1">
        <p className="text-lg font-black">{game.score} / {game.maxScore ?? 10} points</p>
        {weighted && <span className="text-sm font-bold text-slate-600">{game.leagueScore.toFixed(2)} / 10 league pts</span>}
      </div>
    </header>
    <ol aria-label="Challenge levels" className={game.levels.length === 3 ? "grid grid-cols-3 gap-2" : "grid grid-cols-2 gap-2"}>
      {game.levels.map((level, index) => <li key={level.title}>
        <button type="button" onClick={() => choose(index)} aria-pressed={current === index}
          disabled={busy || !weighted || game.completed}
          className={`saints-focus h-full w-full rounded-xl border px-2.5 py-2 text-left ${current === index ? "border-saints-red bg-red-50" : "border-slate-200 bg-slate-50 enabled:hover:bg-slate-100"}`}>
          <span className="block font-black">{level.title}</span>
          <span className="block text-xs font-bold text-slate-600">{level.points} {level.points === 1 ? "pt" : "pts"}{weighted ? " each" : ""}</span>
          <span className="mt-1 block text-xs text-slate-600">{level.status === "locked" ? "Locked" :
            level.status === "skipped" ? "Skipped" : `${level.count}/${level.required} ${level.status === "completed" ? "· Finished" : level.started && !level.count ? "· Tried" : "found"}`}</span>
        </button>
      </li>)}
    </ol>
    <p role="status" aria-live="polite" className="empty:hidden text-sm font-bold text-slate-700">{message}</p>
    {error && <div role="alert" className="space-y-2 text-sm text-red-800"><p>{error}</p>
      <button className={secondaryClass} disabled={busy} onClick={() => { setConfirmFinish(false); load(); }}>Refresh challenge</button></div>}
    {weighted && !game.completed && !question && results ? <div className="space-y-4">
      {results}
      <button className={actionClass} onClick={() => choose(game.questions[0].level)}>
        Continue to {game.levels[game.questions[0].level].title}
      </button>
    </div> : question ? <div className="space-y-3 rounded-2xl bg-slate-50 p-3">
      <p className="text-xs font-bold uppercase tracking-widest text-slate-500">{question.category === "football" ? "Football" : "General knowledge"}</p>
      <div>
        <h2 className="text-balance text-xl font-black leading-snug tracking-tight">{question.prompt}</h2>
        {question.scopeNote && <p className="mt-1 text-base font-medium text-slate-600">{question.scopeNote}</p>}
      </div>
      {pool && <div className="space-y-1">
        <p className="flex justify-between text-sm font-bold"><span>{question.accepted.length} of {question.required} found</span>
          <span>{game.levels[question.level].earned} {game.levels[question.level].earned === 1 ? "pt" : "pts"}</span></p>
        <progress className="block h-2 w-full accent-emerald-700" aria-label="Answers found" value={question.accepted.length} max={question.required} />
      </div>}
      {weighted && !game.levels[question.level].started && <p className="text-sm text-slate-600">
        Try this question to unlock the next one at midnight UK time.
      </p>}
      <form onSubmit={submit} className="space-y-3">
        <label htmlFor="challenge-answer" className="sr-only">Your answer</label>
        <div className="flex flex-wrap gap-2">
          <input ref={input} id="challenge-answer" value={answer} onChange={event => setAnswer(event.target.value)}
            placeholder="Your answer" maxLength={100} autoComplete="off" disabled={busy} className="saints-focus min-h-11 min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-3" />
          <button className={actionClass} disabled={busy || !answer.trim()} type="submit">Check</button>
        </div>
      </form>
      {question.accepted.length > 0 && <div>{!pool && <h3 className="text-sm font-bold">Found {question.accepted.length} of {question.required}</h3>}
        <ul className="mt-2 flex flex-wrap gap-2">{question.accepted.map(name => <li key={name} className="rounded-full bg-white px-3 py-1 text-sm font-bold">{name}</li>)}</ul></div>}
      {confirmFinish ? <div className="space-y-2 border-t border-slate-200 pt-3"><p className="text-sm">{pool ? "Reveal the answers you missed? You’ll keep your points and can still play other levels." : "Skip this level for zero points?"} You can’t add answers to this level afterwards.</p>
        <div className="flex flex-wrap gap-2"><button className={actionClass} disabled={busy} onClick={() => void send(pool ? "finish" : "skip")}>{pool ? "Confirm finish" : "Confirm skip"}</button>
          <button className={secondaryClass} onClick={() => setConfirmFinish(false)}>Cancel</button></div></div> :
        <button className="min-h-11 text-sm font-bold text-slate-600 underline saints-focus" disabled={busy} onClick={() => setConfirmFinish(true)}>{pool ? "Finish & Reveal" : "Skip level"}</button>}
      {!weighted && results && <details><summary className="cursor-pointer text-sm font-bold">Previous levels</summary>{results}</details>}
    </div> : <div className="space-y-4">
      <h2 className="text-xl font-black">Challenge finished</h2>
      <p className="text-sm text-slate-600">Your next questions unlock at midnight UK time.</p>
      {results}
      <DailyJourney current="challenge" summary={`Fulton's Name as Many ${game.date} · ${game.score}/${game.maxScore ?? 10} points`} />
    </div>}
    {!!game.previousSolutions?.length && <details key={game.date} className="space-y-2 border-t border-slate-200">
      <summary className="saints-focus cursor-pointer py-3 text-sm font-bold text-slate-700">Previous answers</summary>
      {game.previousSolutions.map(previous => solutionCard(previous, previous.date))}
    </details>}
  </section>;
}
