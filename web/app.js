// ai-assembler PWA. No framework, no build step. Talks to the API, listens to SSE.

const state = {
	stages: [],
	projects: [],
	selectedStage: null,
	selectedProject: null,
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
		li.onclick = () => { state.selectedProject = project; renderProjects(); renderStages(); renderDetail(); };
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
	try {
		$("lesson").innerHTML = markdown(await api(`/api/stages/${id}/lesson`));
	} catch (e) {
		$("lesson").innerHTML = `<p class="meta">${e.message}</p>`;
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

async function refreshProjects() {
	state.projects = await api("/api/projects");
	if (state.selectedProject) {
		state.selectedProject = state.projects.find((p) => p.id === state.selectedProject.id) || null;
	}
	renderProjects();
	renderStages();
	renderDetail();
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
	} catch (err) {
		logEvent("error", { payload: { message: err.message } });
	}
};

// ---- events (SSE) -------------------------------------------------------------

function listen() {
	const source = new EventSource("/api/events");
	source.onopen = () => $("status").classList.add("live");
	source.onerror = () => $("status").classList.remove("live");
	for (const type of ["hello", "project.created", "gate.started", "gate.check", "gate.finished"]) {
		source.addEventListener(type, (e) => {
			const data = JSON.parse(e.data);
			logEvent(type, data);
			if (type === "gate.finished") refreshProjects();
		});
	}
}

// ---- start --------------------------------------------------------------------

(async function start() {
	const health = await api("/health");
	$("version").textContent = `v${health.version}`;
	state.stages = await api("/api/stages");
	renderStages();
	await refreshProjects();
	if (state.stages.length) await selectStage(state.stages[0].id);
	listen();
	if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
