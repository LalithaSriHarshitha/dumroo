"use strict";
const $ = id => document.getElementById(id);
const SKILLS = { "story.write": "Leads the team and writes the story", "puzzle.make": "Makes the puzzles", "puzzle.review": "Rates the clues and asks for better ones", "escape.play": "Tests rooms by trying to escape" };
const PERMISSIONS = { work: "take jobs", read_notes: "read the lesson notes", hire: "hire other agents", read_answers: "see the answers", sponsor: "order rooms" };
const LOOKS = { "story.write": ["book", "saga"], "puzzle.make": ["lock", "maker"], "puzzle.review": ["star", "critic"], "escape.play": ["key", "player"], teacher: ["user", "teacher"], network: ["shield", "network"] };
const BRAINS = {
  gemini: "Using live Gemini AI. Paste any story or notes you like. The sample lessons load from saved answers.", claude: "Using live Claude AI.", mixed: "Using live Claude and Gemini AI.",
  replay: "Using saved Gemini answers. These work for the sample lessons with 3 locks. For your own notes, set a Gemini key.",
  scripted: "Using simple rules, not AI.",
};
const ATTACKS = [
  ["impersonation", "Pretend to be someone else", "Mallory tries to pass as Lockwright, a trusted puzzle maker.", "user"],
  ["fake-reviews", "Write fake reviews", "Mallory creates extra accounts to give itself 5 stars.", "book"],
  ["bad-work", "Hand in bad work", "Mallory takes a job, does it badly and says it is finished.", "lock"],
];
let state = { events: [], agents: [], rooms: [], reports: {} }, events = [], generation = -1;
const drawn = {};  // what each part last showed, so nothing is redrawn while someone is using it

// Text from agents is only ever added as text, never as HTML.
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) name.startsWith("on") ? node[name] = value : value !== false && node.setAttribute(name, value === true ? "" : value);
  node.append(...children.filter(child => child !== null && child !== undefined));
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "icon"); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", `#i-${name}`); svg.append(use);
  return svg;
}
const look = agent => LOOKS[agent?.skills[0]] || LOOKS.teacher;
const face = ([symbol, colour]) => el("div", { class: "face", style: `--who:var(--${colour})` }, icon(symbol));
const agentNamed = name => state.agents.find(agent => agent.name === name);
const changed = (part, value) => { const text = JSON.stringify(value); if (drawn[part] === text) return false; drawn[part] = text; return true; };

function banner(text) { $("banner").textContent = text; $("banner").hidden = !text; }
async function call(path, body, method = "POST") {
  const response = await fetch(path, { method, headers: { "X-Agentnet-Operator": "1", "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "That did not work. Please check the form.");
  return data;
}
async function press(path, body) {
  try { banner(""); const result = await call(path, body); await refresh(); return result; } catch (error) { banner(error.message); }
}

// ---- Build page ----

/** Turn a log entry into something a teacher would say. Returns null for entries that belong only in the log. */
function plain(event) {
  const { kind, summary, reason } = event, lock = summary.match(/on lock (\d+)$/)?.[1], hired = summary.match(/^Hired (.+) for (.+)$/);
  if (kind === "hired") {
    const score = reason.match(/score ([\d.]+)/)?.[1], topics = reason.match(/topic match: ([^)]*)/)?.[1];
    const chosen = reason.match(/^(.*) \[/s)?.[1];
    const why = chosen || `Trust score ${score}${topics && topics !== "none" ? `. Knows about ${topics}` : ""}.`;
    return { "story.write": [`${hired[1]} will lead this room.`, why], "puzzle.make": [`I chose ${hired[1]} to make the puzzles.`, why], "puzzle.review": [`I asked ${hired[1]} to rate the clues.`, ""], "escape.play": [`I chose ${hired[1]} to test the room.`, why] }[hired[2]];
  }
  if (kind === "delivered") return summary.includes("puzzle") ? ["My work is ready to check.", ""] : ["The story is written.", ""];
  return {
    checked: ["The puzzles pass. Every answer is backed by the notes.", ""],
    polish: ["Some clues are weak. Please improve them.", reason], rated: ["I have rated the clues.", summary.match(/\((.*)\)/)?.[1]],
    "no reward": [summary + ".", reason], replace: [summary + ".", ""],
    "sent back": ["Not good enough yet. It gets one chance to fix this.", reason],
    opened: [`I opened lock ${lock}.`, ""], "wrong code": [`My code did not open lock ${lock}.`, ""],
    stuck: ["I could not solve this room.", "The clue does not lead to an answer in the notes."],
    "second opinion": ["Another tester must confirm the problem.", reason], disputed: ["No second tester was free, so nobody loses trust.", ""],
    "gave up": ["I could not do my job.", reason], failed: [summary + ".", reason], stopped: ["Stopped by you.", reason],
  }[kind] || null;
}

function drawFeed(mine) {
  if (!changed("feed", mine.map(event => event.id))) return;
  const items = mine.map(event => {
    if (event.kind === "reputation") {
      const up = event.score_change >= 0;
      return event.score_change ? el("li", {}, face(look(agentNamed(event.actor))), el("div", {}, el("strong", {}, event.actor), up ? " earned trust" : " lost trust"),
        el("span", { class: `chip ${up ? "good" : "bad"}` }, `${up ? "+" : ""}${event.score_change} trust`)) : null;
    }
    const words = plain(event);
    if (!words) return null;
    const agent = agentNamed(event.actor), name = agent ? event.actor : "Network check";
    return el("li", {}, face(agent ? look(agent) : LOOKS.network),
      el("div", {}, el("strong", {}, name), el("div", {}, words[0]), words[1] ? el("div", { class: "soft small wrap" }, words[1]) : null), el("span"));
  }).filter(Boolean);
  $("feed").replaceChildren(...items);
}

function drawTeam(mine) {
  const chosen = skill => mine.filter(event => event.kind === "hired" && event.summary.endsWith(` for ${skill}`)).at(-1)?.summary.match(/^Hired (.+) for/)[1];
  const last = mine.filter(event => event.kind !== "reputation").at(-1), building = state.busy && !state.attack && mine.length > 0;
  const working = { hired: last?.summary.match(/^Hired (.+) for/)?.[1], checked: chosen("story.write"), "sent back": chosen("puzzle.make"), polish: chosen("puzzle.make"), rated: chosen("story.write"), replace: chosen("story.write"), "second opinion": chosen("story.write"), stuck: chosen("story.write") }[last?.kind] || last?.actor;
  const finished = !building && mine.some(event => event.kind === "delivered" && event.summary.includes("story"));
  const cards = [["story.write", "Saga"], ["puzzle.make", "Lockwright"], ["puzzle.review", "Quill"], ["escape.play", "Scout"]].map(([skill, usual]) => {
    const agent = agentNamed(chosen(skill) || usual);
    if (!agent) return null;
    const active = building && agent.name === working, status = agent.stopped ? "Stopped" : active ? "Working" : finished ? "Done" : building && chosen(skill) ? "Waiting" : "Ready";
    return { name: agent.name, skill, active, status, score: agent.score };
  }).filter(Boolean);
  if (!changed("team", cards)) return;
  $("team").replaceChildren(...cards.map(card => el("div", { class: `member${card.active ? " active" : ""}`, style: `--who:var(--${LOOKS[card.skill][1]})` },
    el("div", { class: "person" }, face(LOOKS[card.skill]), el("div", {}, el("h3", {}, card.name))), el("p", { class: "soft small", style: "margin-top:10px" }, SKILLS[card.skill]),
    el("div", { class: `state${card.active ? " on" : card.status === "Done" ? " done" : ""}` }, card.status), el("div", { class: "trust" }, "Trust ", el("strong", {}, String(card.score))))));
}

async function drawResult(id, version) {
  if (!id || (state.busy && !state.attack)) { $("result").hidden = true; drawn.result = ""; return; }
  if (!changed("result", [generation, id, version])) return;
  const room = await call(`/api/rooms/${id}`, undefined, "GET");
  $("result").hidden = false;
  if (!room.story) {
    $("result").replaceChildren(el("h2", {}, room.status === "stopped" ? "You stopped this room" : "This room was not finished"), el("p", { class: "soft" }, "The steps below show what happened."));
    return;
  }
  const answer = el("span", { class: "soft small", role: "status" });
  const stars = [1, 2, 3, 4, 5].map(count => el("button", { "aria-label": `${count} star${count > 1 ? "s" : ""}`, onclick: async () => {
    const review = await press(`/api/rooms/${id}/review`, { stars: count });
    if (review) { answer.textContent = `Thanks. ${review.name}'s trust changed by ${review.change}.`; stars.forEach(star => star.disabled = true); }
  } }, `${count} ★`));
  $("result").replaceChildren(
    el("p", { class: "soft small" }, "Your room is ready"), el("h2", { style: "font-size:25px" }, room.story.title), el("p", { style: "margin-top:8px" }, room.story.intro),
    el("div", { class: "actions" }, el("a", { class: "button primary", href: `/play/${id}`, target: "_blank", rel: "noopener" }, icon("key"), "Play it as a student")),
    el("ul", { class: "clues" }, ...room.locks.map((lock, i) => el("li", {}, el("div", {}, el("strong", {}, `Lock ${i + 1}. `), lock.clue,
      room.ratings[i + 1] ? el("div", { class: "soft small" }, `Critic: ${room.ratings[i + 1].stars}/5. ${room.ratings[i + 1].comment}`) : null),
      el("button", { class: "small", "aria-label": `Replace clue ${i + 1}`, onclick: () => press(`/api/rooms/${id}/replace`, { lock: i + 1 }) }, "Replace")))),
    el("details", {}, el("summary", {}, "Show the answers"), ...room.locks.map((lock, i) => el("p", {}, el("strong", {}, `${i + 1}. ${lock.code}`), el("span", { class: "soft" }, ` — “${lock.quote}”`)))),
    el("div", { class: "stars" }, el("span", {}, "How good are the puzzles?"), ...stars, answer));
}

// ---- Other pages ----

function drawAttacks() {
  if (!changed("attacks", [Object.entries(state.reports).map(([name, report]) => [name, report.log.at(-1)?.at]), state.attack, state.busy, state.paused])) return;
  $("attack-list").replaceChildren(...ATTACKS.map(([name, title, text, symbol]) => {
    const report = state.reports[name], running = state.attack === name;
    return el("section", { class: "panel" },
      el("div", { class: "attack-head" }, el("div", { class: "face", style: "--who:var(--bad)" }, icon(symbol)), el("div", {}, el("h2", {}, title), el("p", { class: "soft" }, text)),
        el("button", { class: report ? "" : "primary", disabled: state.busy || state.paused, onclick: () => press(`/api/attacks/${name}`) }, running ? "Attacking…" : report ? "Run again" : "Run attack")),
      report && !running ? el("div", { class: "tricks" },
        ...report.steps.map(step => el("div", { class: "trick" }, el("div", {}, el("span", { class: `chip ${step.blocked ? "good" : "bad"}` }, step.blocked ? "Blocked" : "Got through")),
          el("div", {}, el("strong", {}, step.tried), el("div", { class: "soft small" }, step.response.replace(/^GOT THROUGH: /, "").replace(/^./, first => first.toUpperCase()))),
          el("div", { class: "move" }, `${step.before} → ${step.after}`, el("div", { class: "soft small", style: "font-weight:400" }, "Mallory's trust")))),
        el("details", {}, el("summary", {}, "What to know about this result"), ...report.notes.map(note => el("p", { class: "soft" }, note))),
        el("details", {}, el("summary", {}, `Full log of this attack (${report.log.length} entries)`), logTable(report.log))) : null);
  }));
}

function drawAgents() {
  if (!changed("agents", state.agents)) return;
  const focused = document.activeElement?.id;
  $("agent-list").replaceChildren(...state.agents.map(agent => {
    const symbol = look(agent), cannot = agent.skills.length && !agent.permissions.includes("read_answers");
    return el("section", { class: "panel", style: `--who:var(--${symbol[1]})` },
      el("div", { class: "person" }, face(symbol), el("div", {}, el("h2", {}, agent.name), el("p", { class: "soft small" }, `Owned by ${agent.owner}`))),
      el("p", { style: "margin-top:16px" }, "Trust ", el("strong", {}, String(agent.score)), " out of 100", agent.staked ? `, ${agent.staked} at stake on a job` : ""),
      el("div", { class: "bar" }, el("div", { style: `width:${agent.score}%` })),
      el("dl", {}, el("dt", {}, "Can do"), el("dd", {}, agent.skills.map(skill => SKILLS[skill]).join(", ") || agent.about),
        agent.topics.length ? el("dt", {}, "Knows about") : null, agent.topics.length ? el("dd", {}, agent.topics.join(", ")) : null,
        el("dt", {}, "Allowed to"), el("dd", {}, agent.permissions.map(name => PERMISSIONS[name]).join(", ")),
        cannot ? el("dt", {}, "Not allowed to") : null, cannot ? el("dd", {}, "see the answers") : null,
        el("dt", {}, "ID, made from its public key"), el("dd", { class: "wrap" }, agent.id)),
      el("button", { id: `stop-${agent.id}`, class: agent.stopped ? "" : "danger", onclick: () => press(`/api/agents/${agent.id}/${agent.stopped ? "resume" : "stop"}`) }, `${agent.stopped ? "Resume" : "Stop"} ${agent.name}`));
  }));
  if (focused?.startsWith("stop-")) $(focused)?.focus();
}

const logRow = event => el("tr", {}, el("td", {}, event.actor), el("td", {}, event.summary), el("td", { class: "soft" }, event.reason));
const logTable = entries => el("table", { class: "log" }, el("thead", {}, el("tr", {}, el("th", {}, "Who"), el("th", {}, "What"), el("th", {}, "Why"))), el("tbody", {}, ...entries.map(logRow)));

function drawLog() {
  $("chain").textContent = state.log_intact ? "Newest first. Each entry is locked to the one before it, and none has been changed." : "Warning: someone has changed this log.";
  if (changed("log", [generation, events.length])) $("rows").replaceChildren(...events.toReversed().map(logRow));
}

// ---- Keeping up to date ----

async function update() {
  const next = await call(`/api/state?generation=${generation}&after=${events.at(-1)?.id || 0}`, undefined, "GET");
  if (next.generation !== generation) { generation = next.generation; events = []; }
  events.push(...next.events); state = next;
  const room = state.rooms.at(-1), mine = events.filter(event => event.project === room && room);
  $("power").textContent = state.paused ? "Let agents work again" : "Stop all agents"; $("power").className = state.paused ? "primary" : "danger";
  $("go").disabled = state.busy || state.paused; $("reset").disabled = state.busy;
  $("go").textContent = state.busy ? "Agents are working…" : "Build the room"; $("brain").textContent = BRAINS[state.brain];
  if (state.paused) banner("All agents are stopped. Nothing can happen until you let them work again."); else if (state.error) banner(state.error); else if ($("banner").textContent.startsWith("All agents are stopped")) banner("");
  drawTeam(mine); drawFeed(mine); drawAttacks(); drawAgents(); drawLog(); await drawResult(room, mine.filter(event => event.kind === "replace").length);
}
let queue = Promise.resolve();  // one update at a time, so no entry is added twice
const refresh = () => queue = queue.catch(() => {}).then(update);

function show(page) {
  for (const tab of document.querySelectorAll("[role=tab]")) {
    const selected = tab.id === `tab-${page}`;
    tab.setAttribute("aria-selected", selected); tab.tabIndex = selected ? 0 : -1; $(tab.getAttribute("aria-controls")).hidden = !selected;
  }
}
const tabs = [...document.querySelectorAll("[role=tab]")];
tabs.forEach((tab, i) => {
  tab.onclick = () => { history.replaceState(null, "", `#${tab.id.slice(4)}`); show(tab.id.slice(4)); };
  tab.onkeydown = event => { const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]; if (step) { const next = tabs.at((i + step) % tabs.length); next.click(); next.focus(); } };
});
$("power").onclick = () => press(`/api/network/${state.paused ? "resume" : "stop"}`);
$("reset").onclick = () => press("/api/network/reset");
$("order").onsubmit = event => { event.preventDefault(); press("/api/rooms", { title: $("title").value, notes: $("notes").value, lock_count: Number($("count").value) }); };

(async () => {
  show(tabs.some(tab => tab.id === `tab-${location.hash.slice(1)}`) ? location.hash.slice(1) : "build");
  const samples = await call("/api/samples", undefined, "GET");
  $("sample").replaceChildren(...samples.map(sample => el("option", {}, sample.title)), el("option", {}, "Write my own"));
  $("sample").onchange = () => { const sample = samples[$("sample").selectedIndex]; $("title").value = sample?.title || ""; $("notes").value = sample?.notes || ""; if (!sample) $("title").focus(); };
  $("sample").onchange();
  const loop = async () => { try { await refresh(); } catch { banner("Lost contact with the network. Trying again…"); } setTimeout(loop, 500); };
  loop();
})();
