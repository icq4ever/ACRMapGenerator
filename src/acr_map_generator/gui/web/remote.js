// Settings, The game on another PC (remote/): the PC to install on, found on the network or by its address, and paired with
// by the key it shows. On the PC with the game: the apps paired with it and the copies of their projects.
"use strict";

const remote = {
  s: null, // settings().remote: {on, name, where}
  found: [], // remote_find()
  picked: null, // the one chosen in the list
  copies: null, // remote_copies()
  state: {}, // remote_state()
  turn: 0, // of remote.watch: the last one started goes on
};

const REMOTE_WATCH_MS = 5000; // between two looks at the PC with the game

// the colour of its dot (style.css .rm-dot), by its state: red when none
remote.dot = (now) => (now === "preparing" ? "wait" : now === "ok" || now === "wait" ? now : "");

// the PC with the game in the status bar, all the time: whether it answers
remote.drawState = () => {
  inst.drawTarget(remote.state);
  const { name, where, state: now } = remote.state;
  const b = $("rm-state");
  b.hidden = !name;
  if (!name) return;
  b.className = `rm-dot ${remote.dot(now)}`;
  b.textContent = t(`settings.remote.state.${now}`, { name });
  b.title = t("settings.remote.state.title", { name, where });
};

remote.watch = async () => {
  const turn = ++remote.turn;
  let got;
  try {
    got = await api("remote_state");
  } catch (e) {
    got = remote.state.name ? { ...remote.state, state: "down" } : {};
  }
  if (turn !== remote.turn) return;
  const was = remote.state.state;
  const back = remote.state.name === got.name && got.state !== was && (got.state === "preparing" || (got.state === "ok" && was !== "wait"));
  remote.state = got;
  remote.drawState();
  if (back && state.stepNo === STEP.install) inst.refresh(); // what it said was missing is there again
  setTimeout(() => turn === remote.turn && remote.watch(), REMOTE_WATCH_MS);
};
onLanguage(() => remote.drawState());

remote.fail = (message) => {
  $("rm-error").textContent = message || "";
  $("rm-error").hidden = !message;
};

remote.draw = (s) => {
  remote.s = s;
  $("rm-on-row").hidden = $("rm-forget").hidden = !s.name;
  $("rm-on").checked = s.on;
  $("rm-on-text").textContent = s.name ? t("settings.remote.use", { name: s.name, where: s.where }) : "";
  remote.drawFound();
  remote.drawCopies();
};

// Settings opened
remote.open = async () => {
  remote.fail("");
  $("rm-pair").hidden = true;
  try {
    remote.copies = await api("remote_copies");
  } catch (e) {
    remote.copies = null;
  }
  remote.drawCopies();
};

remote.drawFound = () => {
  const n = remote.found.length;
  $("rm-found").textContent = t(remote.looking ? "settings.remote.looking" : n ? "settings.remote.found" : "settings.remote.none", { count: n });
  $("rm-list").replaceChildren(
    ...remote.found.map((pc) => {
      const pick = el("input", { type: "radio", name: "rm-pc", checked: pc === remote.picked });
      pick.onchange = () => {
        remote.picked = pc;
        $("rm-address").value = "";
      };
      return el("label", {}, pick, ` ${pc.name} `, el("span", { className: "muted", textContent: `${pc.addresses[0]}:${pc.port} · ${pc.version}` }));
    }),
  );
};

remote.find = async () => {
  remote.fail("");
  $("rm-pair").hidden = false;
  remote.found = [];
  remote.picked = null;
  remote.looking = true;
  $("rm-find").disabled = true;
  remote.drawFound();
  try {
    remote.found = await api("remote_find");
    remote.picked = remote.found[0] || null;
  } catch (e) {
    remote.fail(e.message); // its address can be typed
  }
  remote.looking = false;
  $("rm-find").disabled = false;
  remote.drawFound();
};

// the pairing key: a box for each character, in two groups
const REMOTE_KEY = 8;

remote.key = {
  boxes: [],
  build: () => {
    const boxes = Array.from({ length: REMOTE_KEY }, (_, i) => {
      const b = el("input", { type: "text", autocomplete: "off", spellcheck: false, ariaLabel: `${i + 1} / ${REMOTE_KEY}` });
      b.onfocus = () => b.select();
      b.oninput = (e) => {
        const typed = e.data && e.data.length === 1 ? e.data : b.value; // the box may still hold the one before
        b.value = "";
        remote.key.put(i, typed);
      };
      b.onpaste = (e) => {
        e.preventDefault();
        remote.key.put(i, e.clipboardData.getData("text"));
      };
      b.onkeydown = (e) => remote.key.down(e, i);
      return b;
    });
    remote.key.boxes = boxes;
    const half = REMOTE_KEY / 2;
    $("rm-key").replaceChildren(...boxes.slice(0, half), el("span", { textContent: "-" }), ...boxes.slice(half));
  },
  // text typed or pasted in box i, with dashes and spaces or not; a whole key fills every box, wherever it is pasted
  put: (i, text) => {
    let chars = text.toUpperCase().replace(/[^A-Z0-9]/g, "");
    if (chars.length >= REMOTE_KEY) {
      chars = chars.slice(-REMOTE_KEY); // the console's line pasted whole ends with the key
      i = 0;
    }
    const { boxes } = remote.key;
    for (const c of chars) if (i < REMOTE_KEY) boxes[i++].value = c;
    boxes[Math.min(i, REMOTE_KEY - 1)].focus();
  },
  down: (e, i) => {
    const { boxes } = remote.key;
    if (e.key === "Enter") {
      e.preventDefault(); // it would close Settings
      remote.pair();
    } else if (e.key === "Backspace" && !boxes[i].value && i) {
      e.preventDefault();
      boxes[i - 1].value = "";
      boxes[i - 1].focus();
    } else if ((e.key === "ArrowLeft" && i) || (e.key === "ArrowRight" && i < REMOTE_KEY - 1)) {
      e.preventDefault();
      boxes[i + (e.key === "ArrowLeft" ? -1 : 1)].focus();
    }
  },
  value: () => remote.key.boxes.map((b) => b.value).join(""),
  clear: () => remote.key.boxes.forEach((b) => (b.value = "")),
};

// a call that changes the settings: they are shown again, and 8 · Install with them
remote.change = async (call, ...args) => {
  remote.fail("");
  try {
    remote.draw((await api(call, ...args)).remote);
    remote.state = remote.s.on ? { name: remote.s.name, where: remote.s.where, state: "wait" } : {};
    remote.drawState();
    remote.watch();
    if (state.stepNo === STEP.install) inst.refresh();
    return true;
  } catch (e) {
    remote.fail(e.message);
    remote.draw(remote.s);
    return false;
  }
};

remote.pair = async () => {
  const typed = $("rm-address").value.trim();
  const pc = remote.picked;
  if (!typed && !pc) return remote.fail(t("settings.remote.pick"));
  $("rm-go").disabled = true;
  const done = await (typed ? remote.change("remote_pair", typed, null, remote.key.value()) : remote.change("remote_pair", pc.addresses, pc.port, remote.key.value()));
  $("rm-go").disabled = false;
  if (!done) return;
  remote.key.clear();
  $("rm-address").value = "";
  $("rm-pair").hidden = true;
  setStatus(t("settings.remote.paired", { name: remote.s.name }));
};

remote.drawCopies = () => {
  const c = remote.copies;
  const row = (text, title, ...buttons) => el("div", { className: "rm-row", title }, el("span", { textContent: text }), ...buttons);
  const button = (key, run) => {
    const b = el("button", { type: "button", textContent: t(key) });
    b.onclick = async () => {
      remote.fail("");
      try {
        const r = await run();
        if (r) remote.copies = r;
      } catch (e) {
        remote.fail(e.message);
      }
      remote.drawCopies();
    };
    return b;
  };
  const out = [];
  if (c && c.apps.length) {
    out.push(el("p", { className: "small", textContent: t("settings.remote.apps") }));
    for (const a of c.apps)
      out.push(row(a.name, "", button("settings.remote.unpair", async () => confirm(t("settings.remote.unpair.confirm", { name: a.name })) && api("remote_unpair", a.app))));
  }
  if (c && c.copies.length) {
    out.push(el("p", { className: "small", textContent: t("settings.remote.copies") }));
    for (const p of c.copies) {
      const inGame = p.installed.length;
      const text = `${p.machine}: ${p.project} (${fmtBytes(p.bytes)})` + (inGame ? ` · ${t("settings.remote.inGame", { count: inGame })}` : "");
      const name = { project: p.project, name: p.machine };
      const act = inGame
        ? button("install.lost.button", async () => {
            if (!confirm(t("settings.remote.takeOut.confirm", { ...name, stages: p.installed.join(", ") }))) return;
            $("settings-dialog").close(); // the job shows in the status bar and in 8 · Install
            await startInstallJob("uninstall_copy", p.app, p.project);
          })
        : button("settings.remote.delete", async () => confirm(t("settings.remote.delete.confirm", name)) && api("remote_delete_copy", p.app, p.project));
      out.push(row(text, p.installed.join(", "), act));
    }
  }
  $("rm-copies").replaceChildren(...out);
};

window.addEventListener("pywebviewready", () => {
  $("rm-state").onclick = () => state.showSettings();
  remote.watch();
  $("rm-find").onclick = remote.find;
  $("rm-go").onclick = remote.pair;
  remote.key.build();
  $("rm-address").onkeydown = (e) => {
    if (e.key === "Enter") e.preventDefault();
  };
  $("rm-on").onchange = (e) => remote.change("remote_use", e.target.checked);
  $("rm-forget").onclick = () => confirm(t("settings.remote.forget.confirm", { name: remote.s.name })) && remote.change("remote_forget");
});
