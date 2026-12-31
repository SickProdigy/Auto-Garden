const artwork = `<svg viewBox="0 0 410 180" aria-hidden="true">
<circle cx="305" cy="83" r="68" fill="#ccec8b"/>
<g fill="#28705a" stroke="#a7d9a0" stroke-width="2" stroke-linejoin="round">
<path d="M75 157V82L149 24H270L344 82V157Z"/>
<path fill="#164939" d="M75 82L149 24L223 82V157H75Z"/>
<path fill="none" d="M75 82H344M149 24V157M112 53H186M223 120H344M263 157V82L189 24M304 157V82L230 24"/>
</g><g fill="#80b877"><path d="M54 158Q9 141 15 99Q58 113 54 158Q39 88 72 65Q95 119 54 158Q80 113 115 121Q109 154 54 158"/>
<path d="M330 158Q282 151 279 114Q318 111 330 158Q320 107 355 88Q370 119 330 158Q369 118 397 127Q380 157 330 158"/></g>
<path stroke="#ccec8b" stroke-width="2" d="M8 158H401"/></svg>`;

const $ = (s) => document.querySelector(s);
const view = $("#view"),
  area = $("#area"),
  modal = $("dialog");
let data = { devices: [], events: [], channels: [] },
  selected = "",
  hours = 24,
  celsius = localStorage.units === "C",
  sequence = 0;
const esc = (v) =>
  String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const temp = (v) =>
  (celsius ? (v - 32) / 1.8 : v).toFixed(1) + (celsius ? " °C" : " °F");
const sensorUnit = (name) =>
  name === "pressure_hpa" ? "hPa" : name === "co2_ppm" ? "ppm" :
  name === "lux" ? "lx" : name === "motion" ? "0 or 1" : "";
const reading = (name, v) =>
  name.startsWith("output/") ? (v ? "Requested on" : "Requested off") :
  name === "motion" ? (v ? "Detected" : "Clear") :
  sensorUnit(name) ? v.toFixed(1) + " " + sensorUnit(name) :
  name === "soil" ? v.toFixed(1)+"% moisture" :
  name.startsWith("humidity_") ? v.toFixed(1) + "% RH" : temp(v);
const ago = (n) =>
  n < 60
    ? n + "s ago"
    : n < 3600
      ? Math.floor(n / 60) + "m ago"
      : Math.floor(n / 3600) + "h ago";
const offline = (b) => !b.contact || data.now - b.contact >= data.offline;
const pill = (label, warn = false) =>
  `<span class="pill ${warn ? "warn" : ""}">${esc(label)}</span>`;
const btn = (label, action, id = "") =>
  `<button data-action="${action}" data-id="${id}">${label}</button>`;
const title = (b) => esc(b.name);
const datetime = (t) => new Date(t * 1000).toLocaleString();
const buttonAdd = btn("＋ Add controller", "register") + btn("Add area","area");
async function api(path, obj) {
  const response = await fetch("/api/" + path, {
    signal: AbortSignal.timeout(15000),
    ...(obj
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Garden": "1" },
          body: JSON.stringify(obj),
        }
      : {}),
  });
  if (!response.ok) {
    const msg = await response.text();
    throw Error(
      response.status === 409 && !msg.startsWith("<")
        ? msg
        : "Request failed (" +
            response.status +
            "). Check the details and refresh.",
    );
  }
  return response.json();
}
function commandNote(b,name) {
  if (offline(b) || b.failures) return "";
  const item = b.status.equipment?.[name];
  if (!item) return "";
  return " · "+esc(item.reason)+(item.remaining ? " · "+Math.max(0,item.remaining-(data.now-b.contact))+"s left" : "");
}
function outputs(b) {
  return Object.entries(b.status.outputs || {})
    .map(
      ([name, on]) =>
        `<div class="line row"><div>${esc(name)}<small>${title(b)}${commandNote(b,name)}</small></div>${offline(b) || b.failures ? pill("Unknown", true) : pill(on ? "Requested on" : "Requested off")}</div>`,
    )
    .join("");
}
function controller(b) {
  const s = b.status;
  const delayed = b.host.startsWith("push:") && data.now - b.contact >= 60;
  const label = !b.contact ? "Awaiting contact" : offline(b) ? "Offline" : b.failures ? "Retrying" : delayed ? "Delayed" : "Online";
  return `<article><div class="row"><h2>${title(b)}</h2>${pill(label, label !== "Online")}</div>
 ${b.incompatible != null ? pill("Unsupported API v" + b.incompatible + " · controls locked", true) : ""}
 <small>${esc(b.host)} · ${b.contact ? "Last contact " + ago(data.now - b.contact) : "Check pairing key and address"}</small>
 ${
   b.contact
     ? `<p>${s.mode === "hold" ? "Hold" : "Automatic"} · Heat ${temp(s.heat)} · Cool ${temp(s.cool)}</p>
 <small>Clock ${esc(s.clock_source || "unknown")} · Firmware ${esc(s.firmware || "unknown")} · API v${esc(s.v)} ${b.failures ? "at last contact" : "compatible"}</small>
 ${s.runtime_seconds ? "<small>Commanded hours · " + s.runtime_seconds.map((v, i) => ["Heat", "Cool", "Fan / demand"][i] + " " + (v / 3600).toFixed(1)).join(" · ") + "</small>" : ""}
 <small>Free heap ${(s.free / 1024).toFixed(1)} KiB · API low ${(s.low / 1024).toFixed(1)} KiB</small>`
     : ""
 }
 ${Array.isArray(s.bench) ? `<small>Max control gap ${esc(s.bench[3])} ms · Idle heap ${esc(s.bench[4])} B</small>` : ""}
 ${b.pending ? pill(esc(b.pending), true) : ""}
 ${outputs(b)}${b.alerts.map((a) => pill(a, true)).join(" ")}
 <p>Inside alerts · ${b.minimum == null ? "No low limit" : temp(b.minimum)} / ${b.maximum == null ? "No high limit" : temp(b.maximum)}</p>
 <small>${b.board ? "Board " + esc(b.board) : "Waiting for signed identity"} · ${b.control ? "Timed holds allowed" : "Read only"}</small>
 <div class="actions">${btn("Plan", "draft", b.id)}${b.contact || b.rules.length ? btn("Rules (" + b.rules.length + ")", "rule", b.id) : ""}${b.board ? btn(b.control ? "Revoke holds" : "Allow holds", "access", b.id) : ""}${btn("Edit", "edit", b.id)}${btn("Alert limits", "limits", b.id)}${b.can_hold && !offline(b) && !b.failures ? btn("Timed hold", "hold", b.id) : ""}${btn("Remove", "remove", b.id)}</div></article>`;
}
function draw() {
  const group = data.devices.filter((b) => b.area === area.value);
  const page = location.hash || "#overview";
  document
    .querySelectorAll("nav a")
    .forEach((a) => a.classList.toggle("active", a.hash === page));
  $("#units").textContent = celsius ? "°C" : "°F";
  area.hidden = !data.areas?.length;
  const hero = `<section class="hero">${artwork}<div><span class="kicker">AUTO-GARDEN &nbsp; / &nbsp; LOCAL</span>
 <h1>${esc(area.value || "Your garden")}</h1>${group.length ? `<p>${group.filter((b) => !offline(b)).length} of ${group.length} controllers online · ${group.reduce((n, b) => n + b.alerts.length, 0)} active alerts</p>` : "<p>Connect a Pico to start collecting readings.</p>"}</div></section>`;
  const suggestions = (data.suggestions || [])
    .map((s, index) => {
      const paired = data.devices.find((d) => d.board === s.board);
      if (paired?.host === s.host) return "";
      return (
        "<article>Unverified announcement · " +
        esc(s.board) +
        " · " +
        esc(s.host) +
        " " +
        (paired
          ? "Review address in Edit for " + title(paired)
          : btn("Review", "review", index)) +
        "</article>"
      );
    })
    .join("");
  if (!group.length) {
    view.innerHTML =
      hero +
      `<article><h2>Pair your first controller</h2><p>Enable the garden API on your Pico and enter its private address and pairing key. Controllers with the same area name appear together.</p>${buttonAdd}${area.value?btn("Remove empty area","empty"):""}</article>${suggestions}`;
    return;
  }
  if (page === "#controllers") {
    view.innerHTML =
      hero +
      buttonAdd +
      suggestions +
      `<div class="grid">${group.map(controller).join("")}</div>`;
    return;
  }
  if (page === "#alarms") {
    const events = data.events.filter((e) =>
      group.some((b) => b.id === e.device),
    );
    view.innerHTML =
      hero +
      `<article><h2>Alarm log</h2><p>Delivery · ${data.channels.map(esc).join(", ") || "Dashboard only"}</p>${events.map((e) => `<div class="line">${esc(e.message)}<small>${datetime(e.at)} · ${esc(e.delivery || "Local")}</small></div>`).join("") || "No recent alarms"}</article>`;
    return;
  }
  const list = group.flatMap((b) =>
    Object.entries({
      ...b.status.sensors,
      ...(b.status.soil ? {soil:b.status.soil[1]==null ? null : [b.status.soil[1],0]} : {}),
      ...Object.fromEntries(Object.entries(b.status.outputs || {}).map(([name,on])=>["output/"+name,[Number(on),0]]))
    }).map(([name, r]) => ({
      b,
      name,
      r,
      id: b.id + "/" + name,
    })),
  );
  const chosen = list.find((x) => x.id === selected) || list[0];
  selected = chosen?.id || "";
  const cards = list
    .map(({ b, name, r }, i) => {
      if(name.startsWith("output/"))return "";
      const elapsed = r ? data.now - b.contact + r[1] : null;
      const stale = offline(b) || !r || elapsed > data.stale;
      return `<button class="reading" data-sample="${i}"><span class="row">${esc(name)}${pill(stale ? "Stale" : "Fresh", stale)}</span><b class="value">${r ? reading(name, r[0]) : "—"}</b><small>${title(b)} · ${r ? ago(elapsed) : "No reading"}</small></button>`;
    })
    .join("");
  const history = chosen
    ? `<article><div class="row"><h2>Reading and command history</h2><select id="range" aria-label="History range">${[1, 6, 24, 168].map((h) => `<option value="${h}" ${h === hours ? "selected" : ""}>${h === 168 ? "7 days" : h + " hours"}</option>`).join("")}</select></div>
 <select id="sensor" aria-label="History sensor">${list.map(({ b, name, id }, i) => `<option value="${i}" ${id === selected ? "selected" : ""}>${title(b)} · ${esc(name)}</option>`).join("")}</select><div id="plot">Loading…</div></article>`
    : '<article>Waiting for sensor data. <a href="#controllers">Check controllers →</a></article>';
  view.innerHTML =
    hero +
    (page === "#history"
      ? history
      : `<div class="grid">${cards}</div><div class="split">${history}<article><div class="row"><h2>Equipment</h2><a href="#controllers">Controllers →</a></div>${group.map(outputs).join("") || "No reported outputs"}</article></div>`);
  if (chosen) {
    $("#sensor").onchange = (e) => {
      selected = list[e.target.value].id;
      draw();
    };
    $("#range").onchange = (e) => {
      hours = +e.target.value;
      draw();
    };
    view.querySelectorAll("[data-sample]").forEach(
      (el) =>
        (el.onclick = () => {
          selected = list[el.dataset.sample].id;
          draw();
          $("#plot").scrollIntoView({ block: "nearest" });
        }),
    );
    plot(chosen, $("#plot"));
  }
}
async function plot({ b, name }, el) {
  let points;
  try {
    points = await api(
      "history/" +
        b.id +
        "?sensor=" +
        encodeURIComponent(name) +
        "&hours=" +
        hours,
    );
  } catch {
    el.textContent = "History unavailable";
    return;
  }
  if (!el.isConnected) return;
  if (!points.length) {
    el.textContent = "No samples in this period";
    return;
  }
  const values = points.map((p) => p[1]);
  const low = Math.min(...values),
    high = Math.max(...values);
  const start = data.now - hours * 3600;
  const coords = points.map(([t, v]) => [
    ((600 * (t - start)) / (data.now - start)).toFixed(2),
    (50 - ((v - (low + high) / 2) * 84) / (high - low || 1)).toFixed(2),
  ]);
  const path = coords
    .map(
      (p, i) =>
        !i || points[i][0] - points[i - 1][0] > data.stale ? "M"+p :
          (name.startsWith("output/") || name === "motion") ? "H"+p[0]+"V"+p[1] : "L"+p,
    )
    .join(" ");
  el.innerHTML = `<svg class="chart" viewBox="0 0 600 100" preserveAspectRatio="none" aria-label="Reading history"><path d="${path}" fill="none" stroke="#25825c" stroke-width="2" vector-effect="non-scaling-stroke"/>${coords.map(([x, y], i) => (!i || points[i][0] - points[i - 1][0] > data.stale ? `<circle cx="${x}" cy="${y}" r="3" fill="#25825c"/>` : "")).join("")}</svg>
 <small class="row"><span>${datetime(start)}</span><span>${datetime(data.now)}</span></small>
 <p>Low ${reading(name, low)} · High ${reading(name, high)} · ${points.length} samples</p><button>Download CSV</button>`;
  el.querySelector("button").onclick = () => {
    const rows = [
      name.startsWith("output/") ? "utc,command_on" :
      sensorUnit(name) ? "utc,"+name :
      name==="soil" ? "utc,soil_percent" :
      name.startsWith("humidity_")
        ? "utc,humidity_percent"
        : "utc,temperature_f",
      ...points.map(([t, v]) => new Date(t * 1000).toISOString() + "," + v),
    ];
    const a = document.createElement("a");
    a.download = "controller-" + b.id + "-" + name + ".csv";
    a.href = URL.createObjectURL(
      new Blob([rows.join("\n")], { type: "text/csv" }),
    );
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
}
view.addEventListener("click", (e) => {
  let { action, id } = e.target.dataset;
  const candidate = action === "review" ? data.suggestions[+id] : null;
  if (candidate) {
    action = "register";
    id = "";
  }
  if (!action) return;
  const b = data.devices.find((d) => d.id === +id);
  const field = (name, label, v = "", attrs = "required") =>
    `<label>${label}<input name="${name}" value="${esc(v ?? "")}" ${attrs}></label>`;
  if (action === "rule") return editRules(b, field);
  if (action === "draft") return editPlan(b, field);
  const numeric = 'type="number" step="any"';
  const [label, inputs] =
    action === "area" ? ["Add area",field("area","New growing area","","required maxlength=60")] :
    action === "empty" ? ["Remove empty area","Remove "+esc(area.value)+"?"] :
    action === "access"
      ? [
          b.control ? "Revoke holds" : "Allow timed holds",
          "The controller must also permit changes locally. Leave disabled until bench testing is complete.",
        ]
      : action === "register" || action === "edit"
        ? [
            b ? "Save controller" : "Add controller",
            field("name", "Controller name", b?.name) +
              field("area", "Growing area", area.value) +
              field(
                "host",
                "Private IPv4 address or push:boardid",
                candidate?.host || b?.host,
              ) +
              field(
                "secret",
                b ? "New key (blank keeps current key)" : "Pairing key",
                "",
                (b ? "" : "required ") +
                  'type="password" pattern="[a-fA-F0-9]{64}" autocomplete="off"',
              ),
          ]
        : action === "limits"
          ? [
              "Save limits",
              field("minimum", "Low temperature (°F)", b.minimum, numeric) +
                field("maximum", "High temperature (°F)", b.maximum, numeric) +
                "Leave blank to disable a limit.",
            ]
          : action === "hold"
            ? [
                b.host.startsWith("push:") ? "Queue hold" : "Start hold",
                `<p>Hold for ${b.status.seconds / 60} minutes, then resume the local schedule.</p>` +
                  field(
                    "heat",
                    "Heating (°F)",
                    b.status.heat,
                    numeric + " required",
                  ) +
                  field(
                    "cool",
                    "Cooling (°F)",
                    b.status.cool,
                    numeric + " required",
                  ),
              ]
            : [
                "Remove controller",
                "This deletes this controller’s stored key, readings and alarm history. The Pico will keep operating.",
              ];
  $("#detail").innerHTML =
    `<h2>${b ? title(b) : "Pair a Pico"}</h2><form id="edit">${inputs}<p role="alert"></p><button>${label}</button></form>`;
  modal.showModal();
  $("#edit").onsubmit = async (event) => {
    event.preventDefault();
    const form = event.target,
      obj = Object.fromEntries(new FormData(form));
    for (const key of ["minimum", "maximum", "heat", "cool"])
      if (key in obj) obj[key] = obj[key] === "" ? null : Number(obj[key]);
    if (action==="empty") {
      await api("area",{area:area.value,remove:true}).then(async()=>{modal.close();await refresh()}).catch(err=>{form.querySelector("[role=alert]").textContent=err.message});
      return;
    }
    if (candidate) obj.board = candidate.board;
    if (action === "access") obj.allow = !b.control;
    if (action === "hold")
      obj.expected = [b.status.heat, b.status.cool, b.status.seconds];
    form.querySelector("button").disabled = true;
    try {
      await api(id ? id + "/" + action : action, obj);
      modal.close();
      await refresh(obj.area);
    } catch (err) {
      form.querySelector("[role=alert]").textContent = err.message;
      form.querySelector("button").disabled = false;
    }
  };
});
async function refresh(preferred) {
  const current = ++sequence;
  try {
    const state = await api("state");
    if (sequence !== current) return;
    data = state;
    const names = data.areas || [...new Set(data.devices.map((d) => d.area))];
    const active = preferred || area.value;
    area.replaceChildren(...names.map((name) => new Option(name, name)));
    if (names.includes(active)) area.value = active;
    $("#connection").textContent =
      "Updated " + new Date(data.now * 1000).toLocaleTimeString();
    draw();
  } catch {
    $("#connection").textContent = "Server unavailable · retrying";
    view.textContent =
      "Readings unavailable. Check the server or reload to sign in.";
    data = { devices: [], channels: [], events: [] };
    modal.close();
  }
}
$("#units").onclick = () => {
  celsius = !celsius;
  localStorage.units = celsius ? "C" : "F";
  draw();
};
area.onchange = draw;
window.onhashchange = draw;
refresh();
setInterval(() => {
  if (!modal.open && !document.hidden) refresh();
}, 15000);

function editPlan(board, field) {
  const draft = board.draft || { pins: board.status.pins || {}, channels:board.status.channels || [], channel_count:board.status.channel_count, schedules: [] };
  const outputs = ["heat","cool","fan","humidifier","dehumidifier","intake","exhaust","light_a","light_b"];
  const inputs = ["inside","outside","humidity_inside","humidity_outside","soil","sda","scl","up","down","resume","buzzer","motion","encoder_a","encoder_b"];
  const roles = inputs.concat(outputs);
  const pin = k => field(k, k.replaceAll("_"," ")+" GPIO",draft.pins[k],'type="number" min="0" max="28"');
  function relay(k) {
    const ch = draft.channels?.find(x=>x.role===k);
    return `<fieldset><legend>${k.replaceAll("_"," ")}</legend>${pin(k)}
      ${field("ch_"+k,"Channel (blank for auto)",ch?.channel,'type="number" min="1" max="8"')}
      ${field("label_"+k,"Circuit label",draft.circuit_labels?.[k],'maxlength="40"')}
      <label>Active level<select name="level_${k}"><option>High</option><option ${ch?.active_low?"selected":""}>Low</option></select></label></fieldset>`;
  }
  function light(k) {
    const rows = draft.equipment?.[k]?.periods || [];
    const text=rows.map(([days,a,b])=>days.join("")+" "+a+" "+b).join("\n");
    return `<label>${k.replace("_"," ")}<textarea name="periods_${k}" rows="3" placeholder="0123456 08:00 20:00">${esc(text)}</textarea></label>`;
  }
  function vent(k) {
    const r = draft.equipment?.[k] || {};
    const n='type="number" step="any"';
    return `<fieldset><legend>${k}</legend><label>Start on<select name="trigger_${k}"><option value="temperature_f">Temperature °F</option><option value="humidity" ${r.humidity!=null?"selected":""}>Humidity %</option></select></label>
      ${field("start_"+k,"Threshold",r.temperature_f??r.humidity,n)}
      ${field("band_"+k,"Band",r.band??2,n)}
      ${field("min_on_"+k,"Minimum on (seconds)",r.min_on??60,n)}
      ${field("min_off_"+k,"Minimum off (seconds)",r.min_off??60,n)}</fieldset>`;
  }
  const rows = Array.from({ length: 4 }, (_, i) => {
    const r = draft.schedules[i] || {};
    return (
      "<fieldset><legend>Period " +
      (i + 1) +
      "</legend>" +
      field("time" + i, "Starts", r.time, 'type="time"') +
      field("name" + i, "Name", r.name, 'maxlength="32"') +
      field(
        "heat" + i,
        "Heat °F",
        r.heater_target,
        'type="number" step="any"',
      ) +
      field("cool" + i, "Cool °F", r.ac_target, 'type="number" step="any"') +
      "</fieldset>"
    );
  });
  $("#detail").innerHTML =
    `<h2>${title(board)} · Plan</h2><p>Draft only. Pins start with reported assignments. Enter a default schedule below. Leave unused roles and periods blank.</p><p>One device per pin · GP0–22 or GP26–28 · four periods maximum. ${board.contact ? "Last sampled low " + Math.round(board.status.low / 1024) + " KiB." : ""} Verify available memory on the board.</p>
 <form id="plan">${field("capacity","Available channels",draft.channel_count??8,'type="number" min="1" max="8" required')}
 <h3>Inputs and panel</h3><div class="plan-grid">${inputs.map(pin).join("")}</div>
 <h3>Relay assignments</h3><small>Circuit labels are notes only. Clear the GPIO to omit a role.</small>
 <div class="plan-grid">${outputs.map(relay).join("")}</div>
 <h3>Lighting windows</h3><small>One period per line. Enter weekday digits (0 Monday to 6 Sunday), start and end. Overnight windows are allowed.</small>
 ${light("light_a")}${light("light_b")}
 <h3>Ventilation</h3><small>Leave the threshold empty to disable.</small><div class="plan-grid">${vent("intake")}${vent("exhaust")}</div>
 <h3>Climate periods</h3>${rows.join("")}<p role="alert"></p><button>Save draft</button></form>
 ${board.draft ? '<button id="download">Export saved JSON</button>' : ""}`;
  modal.showModal();
  if (board.draft)
    $("#download").onclick = () => {
      const a = document.createElement("a");
      a.download = "plan-" + board.id + ".json";
      a.href =
        "data:application/json;charset=utf-8," +
        encodeURIComponent(JSON.stringify(board.draft, null, 2));
      a.click();
    };
  $("#plan").onsubmit = async (e) => {
    e.preventDefault();
    const form = e.target;
    const values = Object.fromEntries(new FormData(form));
    const pins = Object.fromEntries(
      roles.map((k) => [k, values[k] === "" ? null : Number(values[k])]),
    );
    const schedules = [];
    for (let i = 0; i < 4; i++)
      if (values["time" + i])
        schedules.push({
          time: values["time" + i],
          name: values["name" + i],
          heater_target: Number(values["heat" + i]),
          ac_target: Number(values["cool" + i]),
        });
    try {
      const channels=[], circuit_labels={}, equipment={};
      const capacity=Number(values.capacity);
      const used = new Set();
      const active=outputs.filter(k=>pins[k]!=null);
      if(active.length>capacity) throw Error("Too many relay assignments");
      for(const role of active) {
        const n=Number(values["ch_"+role]);
        if(n) {
          if(used.has(n)||n>capacity) throw Error("Check relay channel "+n);
          used.add(n);
        }
        const area=draft.channels?.find(x=>x.role===role)?.area || board.area.slice(0,32);
        channels.push({role,channel:n,area,active_low:values["level_"+role]==="Low"});
        if(values["label_"+role]) circuit_labels[role]=values["label_"+role];
      }
      for(const ch of channels) if(!ch.channel) {
        let n=1;
        while(used.has(n)) n++;
        ch.channel=n;
        used.add(n);
      }
      for(const k of ["light_a","light_b"]) {
        const text=values["periods_"+k].trim();
        if(text) equipment[k]={periods:text.split(/\n/).map(line=>{
          const parts=line.trim().split(/\s+/);
          if(parts.length!==3 || !/^[0-6]+$/.test(parts[0])) throw Error("Use weekdays and two times for "+k);
          return [Array.from(parts[0],Number),parts[1],parts[2]];
        })};
      }
      for(const k of ["intake","exhaust"]) {
        if(values["start_"+k]) equipment[k]={
          [values["trigger_"+k]]:Number(values["start_"+k]),
          band:Number(values["band_"+k]),min_on:Number(values["min_on_"+k]),min_off:Number(values["min_off_"+k])
        };
      }
      await api(board.id + "/draft", { pins, schedules, channels, channel_count:capacity, circuit_labels, equipment });
      modal.close();
      await refresh();
    } catch (err) {
      form.querySelector("[role=alert]").textContent = err.message;
    }
  };
}

function editRules(board, field) {
  const sensors = [
    ...new Set([
      ...Object.keys(board.status.sensors || {}),
      ...board.rules.map((r) => r.sensor),
    ]),
  ];
  $("#detail").innerHTML =
    `<h2>${title(board)} · Rules</h2><p>One rule per sensor. Preview uses the latest stored reading. No relay commands.</p>
 <label>Sensor<select id="source">${sensors.map((s) => `<option>${esc(s)}</option>`).join("")}</select></label><div id="editor"></div>`;
  const source = $("#source");
  function update() {
    const sensor = source.value;
    const rule = board.rules.find((r) => r.sensor === sensor);
    const attrs = 'type="number" step="any" required';
    $("#editor").innerHTML = `<form id="automation">
 <label>Trigger<select name="direction"><option value="above">At or above</option><option value="below">At or below</option></select></label>
 ${field("threshold", sensorUnit(sensor) ? "Threshold ("+sensorUnit(sensor)+")" : sensor.startsWith("humidity_") ? "Threshold (% RH)" : "Threshold (°F)", rule?.threshold, attrs)}
 ${field("band", "Hysteresis", rule?.band ?? (sensor === "motion" ? 1 : 2), attrs)}
 ${field("cooldown", "Cooldown (seconds)", rule?.cooldown ?? 300, attrs)}
 <label>Condition<select name="condition"><option value="always">Any mode</option><option value="automatic">Automatic mode only</option></select></label>
 <label>Action<select name="effect"><option value="log">Record locally</option><option value="notify">Record and notify</option></select></label>
 <p role="status">${rule?.active ? "Active" : ""}</p>
 <button value="preview">Preview</button><button value="rule">Save rule</button>${rule ? '<button formnovalidate value="unrule">Delete rule</button>' : ""}</form>`;
    const form = $("#automation");
    if (rule)
      for (const k of ["direction", "effect", "condition"])
        form.elements[k].value = rule[k];
    form.onsubmit = async (e) => {
      e.preventDefault();
      const action = e.submitter.value;
      const obj = { sensor, ...Object.fromEntries(new FormData(form)) };
      for (const k of ["threshold", "band", "cooldown"])
        obj[k] = Number(obj[k]);
      const output = form.querySelector("[role=status]");
      try {
        const result = await api(board.id + "/" + action, obj);
        if (action === "preview") output.textContent = result.decision;
        else {
          modal.close();
          await refresh();
        }
      } catch (err) {
        output.textContent = err.message;
      }
    };
  }
  source.onchange = update;
  update();
  modal.showModal();
}

$("#storage").onclick = async () => {
  const panel = $("#detail");
  panel.textContent = "Checking database…";
  modal.showModal();
  try {
    const info = await api("storage");
    const engine = info.engine === "mariadb" ? "MariaDB" : "SQLite";
    const retention = info.retention_months ? info.retention_months + " calendar months" : info.retention_days ? info.retention_days + " days" : "Unlimited";
    panel.innerHTML = `<h2>Database</h2><p>Active · <b>${engine}</b> · Retention · ${retention}</p>
      <p role="status">${info.pending ? "Saved settings await a dashboard restart." : ""}</p>`;
    if (info.managed || (!info.host && info.engine !== "sqlite")) {
      panel.insertAdjacentHTML("beforeend", "<p>Managed by server configuration. See DATABASE.md for setup options.</p>");
      return;
    }
    panel.insertAdjacentHTML("beforeend", `
      <form id="database-settings">
        <label>Storage engine<select name="engine"><option value="sqlite">SQLite</option><option value="mariadb">MariaDB</option></select></label>
        <fieldset><legend>MariaDB · ${esc(info.host)}:${info.port}</legend>
          <label>Dedicated database<input name="name" required value="auto_garden"></label>
          <label>User<input name="user" required value="auto_garden" autocomplete="off"></label>
          <label>Password<input name="password" required type="password" autocomplete="new-password"></label>
        </fieldset>
        <label>Keep readings and events<select name="unit"><option value="all">Forever</option><option value="days">Days</option><option value="months">Calendar months</option></select></label>
        <label id="duration">How many?<input name="duration" value="${info.retention_months || info.retention_days || 1}" min="1" type="number" required></label>
        <p>Saving initializes tables. Restart the dashboard to switch. Existing data stays in its original database. Shorter retention deletes older records after restart.</p>
        <div class="actions"><button value="test">Test connection</button><button value="save">Save for restart</button></div>
      </form>`);
    const form = $("#database-settings");
    const status = panel.querySelector("[role=status]");
    const select = form.elements.engine;
    const fields = form.querySelector("fieldset");
    if (!info.host) select.querySelector('[value="mariadb"]').remove();
    const unit = form.elements.unit;
    const duration = form.elements.duration;
    unit.value = info.retention_months ? "months" : info.retention_days ? "days" : "all";
    unit.onchange = () => {
      duration.disabled = $("#duration").hidden = unit.value === "all";
      duration.max = unit.value === "months" ? 1200 : 36500;
    };
    unit.onchange();
    select.value = info.engine;
    select.onchange = () => {
      fields.hidden = fields.disabled = select.value === "sqlite";
      form.querySelector('[value="test"]').hidden = fields.hidden;
    };
    select.onchange();
    form.onsubmit = async (event) => {
      event.preventDefault();
      const action = event.submitter.value;
      if (action === "save" && !confirm("Save for next restart? Data will not be copied.")) return;
      const settings = Object.fromEntries(new FormData(form));
      settings.retention_days = unit.value === "days" ? Number(duration.value) : 0;
      settings.retention_months = unit.value === "months" ? Number(duration.value) : 0;
      delete settings.unit;
      delete settings.duration;
      status.textContent = "Checking settings…";
      try {
        await api("storage", { ...settings, action });
        status.textContent = action === "test" ? "Connected. No changes made." : "Saved. Restart the dashboard to apply.";
        if (action === "save") form.elements.password.value = "";
      } catch (err) {
        status.textContent = err.message;
      }
    };
  } catch (err) {
    panel.textContent = err.message;
  }
};
