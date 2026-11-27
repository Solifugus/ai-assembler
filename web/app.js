// ai-assembler PWA. No framework, no build step. Talks to the API, listens to SSE.

const state = {
	stages: [],
	projects: [],
	selectedStage: null,
	selectedProject: null,
	models: [],
	explaining: null,
	run: null,       // RunHistory for the selected project
	running: false,
	corpus: null,    // CorpusStatus
	ingesting: false,
};

const $ = (id) => document.getElementById(id);

async function api(path, options) {
	const res = await fetch(path, options);
	if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
	const type = res.headers.get("content-type") || "";
	return type.includes("json") ? res.json() : res.text();
}

function logEvent(type, data) {
	const line = `${new Date().toLocaleTimeString()} ${type} ${data ? JSON.stringify(data.payload || {}) : ""}`;
	const log = $("event-log");
	log.textContent += line + "\n";
	log.scrollTop = log.scrollHeight;
}

// ---- rendering --------------------------------------------------------------

function renderStages() {
	const list = $("stage-list");
	list.innerHTML = "";
	const current = state.selectedProject?.current_stage;
	for (const stage of state.stages) {
		const li = document.createElement("li");
		li.textContent = stage.title;
		const meta = document.createElement("div");
		meta.className = "meta";
		meta.textContent = `${stage.task_count} tasks · ${stage.gate_count} gate checks`;
		li.append(meta);
		if (stage.id === state.selectedStage?.id) li.classList.add("selected");
		if (stage.id === current) li.classList.add("current");
		li.onclick = () => selectStage(stage.id);
		list.append(li);
	}
}

function renderProjects() {
	const list = $("project-list");
	list.innerHTML = "";
	if (!state.projects.length) {
		list.innerHTML = `<li class="meta">No projects yet. Add one below; the stages become its path.</li>`;
	}
	for (const project of state.projects) {
		const li = document.createElement("li");
		li.textContent = project.name;
		const meta = document.createElement("div");
		meta.className = "meta";
		meta.textContent = `${project.root} · at ${project.current_stage}`;
		li.append(meta);
		if (project.id === state.selectedProject?.id) li.classList.add("selected");
		li.onclick = () => { state.selectedProject = project; renderProjects(); renderStages(); renderDetail(); refreshRun(); };
		list.append(li);
	}
}

function renderDetail() {
	const stage = state.selectedStage;
	if (!stage) return;
	$("detail-title").textContent = `${stage.id.split("-")[0]}. ${stage.title}`;
	$("detail-summary").textContent = stage.summary;

	const tasks = $("detail-tasks");
	tasks.innerHTML = "<h2>Tasks</h2>";
	for (const task of stage.tasks) {
		const div = document.createElement("div");
		div.className = "task";
		div.innerHTML = `<strong>${task.title}</strong><div class="deliverable">→ ${task.deliverable}</div><div>${task.description || ""}</div>`;
		tasks.append(div);
	}

	const gate = $("detail-gate");
	gate.innerHTML = "<h2>Gate</h2>";
	const result = state.selectedProject?.gates?.[stage.id];
	stage.gate.forEach((check, i) => {
		const div = document.createElement("div");
		const outcome = result ? (result.checks[i]?.passed ? "pass" : "fail") : "todo";
		div.className = `check ${outcome}`;
		div.textContent = describeCheck(check);
		gate.append(div);
	});
	if (state.selectedProject) {
		const scaffoldBtn = document.createElement("button");
		scaffoldBtn.textContent = `Scaffold stage ${stage.id.split("-")[0]} into ${state.selectedProject.name}`;
		scaffoldBtn.title = "Write the task skeletons (docstrings, signatures, failing tests); files already there are kept";
		scaffoldBtn.onclick = scaffoldStage;
		gate.append(scaffoldBtn);
		const btn = document.createElement("button");
		btn.textContent = `Run gate for ${state.selectedProject.name}`;
		btn.onclick = runGate;
		gate.append(btn);
	} else {
		const p = document.createElement("div");
		p.className = "meta";
		p.textContent = "Select a project to run this gate against it.";
		gate.append(p);
	}
}

function renderRun() {
	const box = $("detail-run");
	const project = state.selectedProject;
	if (!project) { box.innerHTML = `<div class="meta">Pipeline: select a project to run it through the gates.</div>`; return; }
	const run = state.run;
	const status = run?.status;
	const outcome = state.running ? "running" : (status?.outcome || "idle");
	let html = `<div>Pipeline for <b>${project.name}</b>: <span class="outcome ${outcome}">${outcome}</span>`;
	if (status?.opened) html += ` — ${status.opened} is open; do its tasks, then continue.`;
	else if (outcome === "failed" && status?.stage_id) html += ` — the ${status.stage_id} gate failed.`;
	else if (outcome === "complete") html += ` — every gate passed.`;
	else if (outcome === "idle") html += ` — at ${project.current_stage}.`;
	html += `</div>`;
	if (status?.hint) {
		html += `<div class="hint"><div>${status.hint.summary}</div><ul>${status.hint.steps.map((s) => `<li>${s}</li>`).join("")}</ul>`;
		if (status.hint.task) html += `<div class="meta">task: ${status.hint.task}</div>`;
		html += `</div>`;
	}
	if (run?.checkpoints?.length) {
		html += `<div class="checkpoints">${run.checkpoints.length} checkpoint${run.checkpoints.length === 1 ? "" : "s"}`;
		const last = run.checkpoints[0];
		if (last.created_at) html += ` · last ${new Date(last.created_at).toLocaleString()}`;
		if (last.next.length) html += ` · resumes at ${last.next.join(", ")}`;
		html += `</div>`;
	}
	box.innerHTML = html;
	const btn = document.createElement("button");
	btn.textContent = outcome === "paused" ? "Continue the pipeline" : "Run the pipeline";
	btn.disabled = state.running;
	btn.onclick = runPipeline;
	box.append(btn);
}

function renderConcepts() {
	const box = $("detail-concepts");
	box.innerHTML = "<h2>Concepts</h2>";
	for (const concept of state.selectedStage.concepts) {
		const chip = document.createElement("span");
		chip.className = "chip";
		chip.textContent = concept;
		chip.title = "Ask the tutor to explain this concept";
		chip.onclick = () => explain(concept, chip);
		box.append(chip);
	}
}

function renderModels() {
	const select = $("provider-select");
	select.innerHTML = "";
	for (const m of state.models) {
		const opt = document.createElement("option");
		opt.value = m.name;
		opt.textContent = `${m.name} · ${m.model}`;
		opt.selected = m.default;
		select.append(opt);
	}
}

function renderUsage(report) {
	const t = report.totals;
	const tokens = t.input_tokens + t.output_tokens + t.cache_read_tokens + t.cache_write_tokens;
	$("usage").textContent = `${t.calls} calls · ${tokens.toLocaleString()} tok · $${t.cost_usd.toFixed(4)}`;
}

function renderHealth(health) {
	$("version").textContent = `v${health.version}`;
	$("store").textContent = `${health.store} store`;
	const c = health.cache;
	$("cache").textContent = c ? `${c.cache} cache · ${c.exact_hits + c.semantic_hits} hits / ${c.misses} misses` : "cache off";
	const b = $("breakers");
	b.innerHTML = "";
	for (const [name, state] of Object.entries(health.providers || {})) {
		const span = document.createElement("span");
		span.className = state.state;
		span.textContent = `${name}: ${state.state.replace("_", "-")}`;
		span.title = state.last_error || "no failures";
		b.append(span, document.createTextNode(" "));
	}
}

async function refreshHealth() {
	try { renderHealth(await api("/health")); } catch (e) { /* header stays as it was */ }
}

function renderOperations(ops) {
	const el = $("budgets");
	const by = Object.fromEntries(ops.budgets.map((b) => [b.name, b]));
	const fmt = (b, f) => (b.value === null ? "–" : f(b.value));
	const cls = (b) => (b.within === null ? "" : b.within ? "within" : "over");
	el.innerHTML = "";
	const parts = [
		[by.cost_per_question, fmt(by.cost_per_question, (v) => `$${v.toFixed(4)}/q`)],
		[by.latency_p95, fmt(by.latency_p95, (v) => `p95 ${(v / 1000).toFixed(1)}s`)],
		[by.availability, fmt(by.availability, (v) => `${(v * 100).toFixed(1)}% up`)],
	];
	parts.forEach(([b, text], i) => {
		const span = document.createElement("span");
		span.className = cls(b);
		span.textContent = text;
		span.title = `${b.name}: budget ${b.limit} ${b.unit}`;
		if (i) el.append(document.createTextNode(" · "));
		el.append(span);
	});
	el.title = `${ops.questions} questions, ${ops.cached} cached, ${ops.failed} failed; click for the full report`;
}

async function refreshOperations() {
	try { renderOperations(await api("/api/operations")); } catch (e) { /* header stays as it was */ }
}

function renderSpan(span, total) {
	const div = document.createElement("div");
	div.className = `span ${span.status}`;
	const bar = document.createElement("span");
	bar.className = "bar";
	bar.style.width = `${Math.max(1, (span.duration_ms / total) * 100)}%`;
	const a = span.attributes;
	let label = span.name;
	if (a["gen_ai.request.model"]) label += ` ${a["gen_ai.request.model"]} (${a.purpose || ""}) ${a["gen_ai.usage.input_tokens"]}→${a["gen_ai.usage.output_tokens"]} tok`;
	else if (a.reranker) label += ` ${a.reranker}, ${a.candidates} candidates`;
	else if (a.lexical !== undefined) label += ` lexical ${a.lexical} · dense ${a.dense} · fused ${a.fused}`;
	else if (a.cached) label += ` ${a.cached}`;
	if (span.error) label += ` — ${span.error}`;
	div.append(bar, document.createTextNode(` ${span.duration_ms.toFixed(0)} ms  ${label}`));
	const children = document.createElement("div");
	children.className = "children";
	for (const c of span.children) children.append(renderSpan(c, total));
	div.append(children);
	return div;
}

async function refreshTrace() {
	try {
		const traces = await api("/api/traces?limit=5");
		const t = traces.find((x) => x.name === "tutor.ask" || x.name === "tutor.explain");
		const box = $("trace-tree");
		box.innerHTML = "";
		if (!t) { box.textContent = "no trace yet"; return; }
		box.append(renderSpan(t.root, t.root.duration_ms || 1));
	} catch (e) { /* the details stay closed */ }
}

function renderCorpus() {
	const el = $("corpus");
	const c = state.corpus;
	el.classList.toggle("busy", state.ingesting);
	if (state.ingesting) { el.textContent = "ingesting…"; return; }
	el.textContent = c ? `${c.documents} docs · ${c.chunks} chunks${c.embedded < c.chunks ? ` (${c.embedded} embedded)` : ""}` : "corpus ?";
}

async function refreshCorpus() {
	try { state.corpus = await api("/api/corpus"); } catch (e) { state.corpus = null; }
	renderCorpus();
}

async function ingest() {
	if (state.ingesting) return;
	state.ingesting = true;
	renderCorpus();
	try {
		const r = await api("/api/corpus/ingest", { method: "POST" });
		logEvent("corpus.ingested", { payload: r });
	} catch (e) {
		logEvent("error", { payload: { message: e.message } });
	}
	state.ingesting = false;
	await refreshCorpus();
	refreshUsage();
}

function renderHits(hits) {
	const box = $("search-hits");
	box.innerHTML = hits.length ? "" : `<div class="meta">No passages matched.</div>`;
	hits.forEach((h, i) => {
		const div = document.createElement("div");
		div.className = "hit";
		const source = h.source.split("/").slice(-2).join("/");
		div.innerHTML = `<b>[${i + 1}] ${h.heading}</b> · ${source} · <span class="ranks">lexical ${h.lexical_rank ?? "–"} · dense ${h.dense_rank ?? "–"} · score ${h.score.toFixed(2)}</span><p></p>`;
		div.querySelector("p").textContent = h.text.slice(0, 300) + (h.text.length > 300 ? "…" : "");
		box.append(div);
	});
}

async function search(q) {
	const box = $("search-hits");
	box.innerHTML = `<div class="busy">Searching…</div>`;
	try {
		renderHits(await api(`/api/search?${new URLSearchParams({ q, k: 6 })}`));
	} catch (e) {
		box.innerHTML = `<div class="meta">${e.message}</div>`;
	}
	refreshUsage();
}

function describeCheck(check) {
	if (check.kind === "path_exists") return `${check.path} exists`;
	if (check.kind === "command") return `\`${check.run}\` succeeds`;
	return `${check.metric} ≥ ${check.min} on ${check.suite}`;
}

// Minimal markdown: headings, code fences, inline code, bold, lists, paragraphs, tables.
function markdown(text) {
	const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
	const inline = (s) => esc(s)
		.replace(/`([^`]+)`/g, "<code>$1</code>")
		.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
		.replace(/\*([^*]+)\*/g, "<em>$1</em>");
	const lines = text.split("\n");
	let html = "", inCode = false, inList = false, para = [];
	const flush = () => { if (para.length) { html += `<p>${inline(para.join(" "))}</p>`; para = []; } };
	const endList = () => { if (inList) { html += "</ul>"; inList = false; } };
	for (const raw of lines) {
		if (raw.startsWith("```")) { flush(); endList(); inCode = !inCode; html += inCode ? "<pre>" : "</pre>"; continue; }
		if (inCode) { html += esc(raw) + "\n"; continue; }
		const h = raw.match(/^(#{1,3}) (.*)/);
		if (h) { flush(); endList(); html += `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`; continue; }
		if (raw.startsWith("|")) {
			flush(); endList();
			if (/^\|[\s:-]+\|/.test(raw)) continue;
			const cells = raw.split("|").slice(1, -1).map((c) => `<td>${inline(c.trim())}</td>`).join("");
			html += html.endsWith("</tr>") ? `<tr>${cells}</tr>` : `<table><tr>${cells}</tr>`;
			continue;
		}
		if (html.endsWith("</tr>")) html += "</table>";
		const li = raw.match(/^[-*] (.*)/);
		if (li) { flush(); if (!inList) { html += "<ul>"; inList = true; } html += `<li>${inline(li[1])}</li>`; continue; }
		if (!raw.trim()) { flush(); endList(); continue; }
		para.push(raw.trim());
	}
	flush(); endList();
	if (html.endsWith("</tr>")) html += "</table>";
	return html;
}

// ---- actions ----------------------------------------------------------------

async function selectStage(id) {
	state.selectedStage = await api(`/api/stages/${id}`);
	renderStages();
	renderDetail();
	renderConcepts();
	$("tutor-answer").innerHTML = "";
	$("tutor-explain").textContent = "";
	try {
		$("lesson").innerHTML = markdown(await api(`/api/stages/${id}/lesson`));
	} catch (e) {
		$("lesson").innerHTML = `<p class="meta">${e.message}</p>`;
	}
}

async function refreshRun() {
	const project = state.selectedProject;
	if (!project) { state.run = null; renderRun(); return; }
	try { state.run = await api(`/api/projects/${project.id}/run`); } catch (e) { state.run = null; }
	renderRun();
}

async function runPipeline() {
	const project = state.selectedProject;
	if (!project || state.running) return;
	state.running = true;
	renderRun();
	try {
		await api(`/api/projects/${project.id}/run`, { method: "POST" });
	} catch (e) {
		logEvent("error", { payload: { message: e.message } });
	}
	state.running = false;
	await refreshProjects();
	await refreshRun();
	refreshUsage();
}

async function scaffoldStage() {
	const project = state.selectedProject;
	const stage = state.selectedStage;
	if (!project || !stage) return;
	try {
		const report = await api(`/api/projects/${project.id}/scaffold?stage_id=${stage.id}`, { method: "POST" });
		logEvent("scaffold.report", { payload: { created: report.created.length, kept: report.kept.length } });
	} catch (e) {
		logEvent("error", { payload: { message: e.message } });
	}
}

async function runGate() {
	const project = state.selectedProject;
	const stage = state.selectedStage;
	if (!project || !stage) return;
	try {
		await api(`/api/projects/${project.id}/gate?stage_id=${stage.id}`, { method: "POST" });
	} catch (e) {
		logEvent("error", { payload: { message: e.message } });
	}
	await refreshProjects();
}

async function refreshUsage() {
	try { renderUsage(await api("/api/usage")); } catch (e) { /* header stays as it was */ }
	refreshHealth();
}

function selectedProvider() {
	return $("provider-select").value || undefined;
}

async function ask(question) {
	const stage = state.selectedStage;
	if (!stage) return;
	const box = $("tutor-answer");
	box.innerHTML = `<div class="busy">Asking ${selectedProvider()}…</div>`;
	try {
		const a = await api("/api/tutor/ask", {
			method: "POST",
			headers: { "content-type": "application/json" },
			body: JSON.stringify({ stage: stage.id, question, provider: selectedProvider() }),
		});
		box.innerHTML = `<p>${markdown(a.answer).replace(/^<p>|<\/p>$/g, "")}</p>`;
		for (const c of a.citations) {
			const div = document.createElement("div");
			div.className = "citation";
			const source = c.source.split("/").slice(-2).join("/");
			div.innerHTML = `<span class="ref">[${c.ref}]</span><b>${c.heading}</b> · ${source}<br>`;
			div.append(document.createTextNode(c.text));
			box.append(div);
		}
		const meta = document.createElement("div");
		meta.className = "meta";
		meta.textContent = `confidence ${(a.confidence * 100).toFixed(0)}% · ${a.passages} passages read` + (a.next_task ? ` · next task: ${a.next_task}` : "");
		if (a.cached) {
			const tag = document.createElement("span");
			tag.className = "cached";
			tag.textContent = ` · ${a.cached} cache hit, no model call`;
			meta.append(tag);
		}
		box.append(meta);
	} catch (e) {
		box.innerHTML = `<div class="meta">${e.message}</div>`;
	}
	refreshUsage();
	refreshOperations();
	refreshTrace();
}

function explain(concept, chip) {
	const stage = state.selectedStage;
	if (!stage || state.explaining) return;
	state.explaining = concept;
	document.querySelectorAll(".chip.active").forEach((c) => c.classList.remove("active"));
	chip.classList.add("active");
	const box = $("tutor-explain");
	box.textContent = "";
	const params = new URLSearchParams({ stage: stage.id, concept });
	if (selectedProvider()) params.set("provider", selectedProvider());
	const source = new EventSource(`/api/tutor/explain?${params}`);
	const finish = () => { source.close(); state.explaining = null; chip.classList.remove("active"); refreshUsage(); refreshOperations(); refreshTrace(); };
	source.addEventListener("token", (e) => { box.textContent += JSON.parse(e.data).text; });
	source.addEventListener("done", finish);
	source.addEventListener("error", (e) => {
		if (e.data) box.textContent += `\n[${JSON.parse(e.data).message}]`;
		finish();
	});
	source.onerror = finish;
}

$("tutor-form").onsubmit = (e) => {
	e.preventDefault();
	const form = new FormData(e.target);
	ask(form.get("question"));
};

$("search-form").onsubmit = (e) => {
	e.preventDefault();
	search(new FormData(e.target).get("q"));
};

$("corpus").onclick = ingest;
$("budgets").onclick = async () => {
	const ops = await api("/api/operations");
	logEvent("operations", { payload: { questions: ops.questions, cached: ops.cached, failed: ops.failed, cost_usd: ops.cost_usd, per_question: ops.cost_per_question_usd, availability: ops.availability, latency: ops.latency } });
};

async function refreshProjects() {
	state.projects = await api("/api/projects");
	if (state.selectedProject) {
		state.selectedProject = state.projects.find((p) => p.id === state.selectedProject.id) || null;
	}
	renderProjects();
	renderStages();
	renderDetail();
	renderRun();
}

$("project-form").onsubmit = async (e) => {
	e.preventDefault();
	const form = new FormData(e.target);
	try {
		state.selectedProject = await api("/api/projects", {
			method: "POST",
			headers: { "content-type": "application/json" },
			body: JSON.stringify({ name: form.get("name"), root: form.get("root") }),
		});
		e.target.reset();
		await refreshProjects();
		await refreshRun();
	} catch (err) {
		logEvent("error", { payload: { message: err.message } });
	}
};

// ---- events (SSE) -------------------------------------------------------------

function listen() {
	const source = new EventSource("/api/events");
	source.onopen = () => $("status").classList.add("live");
	source.onerror = () => $("status").classList.remove("live");
	const types = ["hello", "project.created", "gate.started", "gate.check", "gate.finished", "run.started", "run.node", "run.finished", "tutor.asked", "tutor.answered", "model.usage", "corpus.document", "corpus.ingested", "retrieval.search", "cache.hit", "router.routed", "evals.item", "evals.finished", "scaffold.created", "scaffold.finished"];
	for (const type of types) {
		source.addEventListener(type, (e) => {
			const data = JSON.parse(e.data);
			if (type === "model.usage") {
				const u = data.payload;
				logEvent(type, { payload: { model: `${u.provider}/${u.model}`, purpose: u.purpose, tokens: u.input_tokens + u.output_tokens, ms: Math.round(u.latency_ms), usd: u.cost_usd } });
				return;
			}
			logEvent(type, data);
			if (type === "gate.finished") refreshProjects();
			if (type === "corpus.ingested") refreshCorpus();
		});
	}
}

// ---- start --------------------------------------------------------------------

(async function start() {
	renderHealth(await api("/health"));
	state.stages = await api("/api/stages");
	state.models = await api("/api/models");
	renderModels();
	renderStages();
	refreshUsage();
	refreshCorpus();
	refreshOperations();
	await refreshProjects();
	if (state.stages.length) await selectStage(state.stages[0].id);
	listen();
	if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
