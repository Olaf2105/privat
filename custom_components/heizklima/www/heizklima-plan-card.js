/* Heizklima – Wochenplan-Editor
 * Zeiten und Temperaturen direkt in der Wochenansicht eintragen.
 * Schreibt in die Zeitplan-Helfer (schedule.*), die Heizklima liest.
 *
 * type: custom:heizklima-plan-card
 * rooms:
 *   - { name: Wohnzimmer, climate: climate.heizklima_wohnzimmer, schedule: schedule.heizplan_wohnzimmer }
 */
const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const DN = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];

const toMin = (s) => { const p = String(s).split(":").map(Number); return p[0] * 60 + (p[1] || 0); };
const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const col = (t) => (t >= 22.5 ? "#e8590c" : t >= 21.5 ? "#f08c00" : t >= 20.5 ? "#f59f00" : t >= 19 ? "#d9a400" : "#4dabf7");
const fmt = (v) => String(v).replace(".", ",");

class HeizklimaPlanCard extends HTMLElement {
  setConfig(config) {
    if (!config.rooms || !config.rooms.length) throw new Error("rooms fehlt");
    this._config = config;
    this._room = 0;
    this._edit = null;      // {day, idx|null, from, to, temp}
    this._msg = "";
    this._plans = null;     // schedule/list Ergebnis, nach id
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { this._load(); return; }
    // Kopfwerte (Komfort/Nacht) aktuell halten, Editor nicht stören
    if (!this._edit) this._renderHead();
  }

  getCardSize() { return 9; }
  getGridOptions() { return { columns: "full", rows: "auto" }; }

  async _load() {
    try {
      const list = await this._hass.callWS({ type: "schedule/list" });
      this._plans = Object.fromEntries(list.map((s) => [s.id, s]));
    } catch (e) {
      this._msg = "Zeitpläne nicht lesbar: " + (e.message || e);
    }
    this._render();
  }

  get _r() { return this._config.rooms[this._room]; }
  get _sid() { return this._r.schedule.replace(/^schedule\./, ""); }
  get _plan() { return this._plans && this._plans[this._sid]; }
  get _comfort() {
    const st = this._hass.states[this._r.climate];
    const num = this._r.comfort || this._r.climate.replace("climate.heizklima_", "number.heizung_") + "_komforttemperatur";
    const n = this._hass.states[num];
    return n ? Number(n.state) : null;
  }
  get _night() {
    const st = this._hass.states[this._r.climate];
    return st ? st.attributes.nacht_temp : null;
  }

  _blocks(day) {
    const p = this._plan; if (!p) return [];
    return (p[day] || []).map((b) => ({
      from: toMin(b.from), to: b.to.startsWith("24") || b.to === "00:00:00" ? 1440 : toMin(b.to),
      temp: b.data && b.data.temperature != null ? Number(b.data.temperature) : null,
    })).sort((a, b) => a.from - b.from);
  }

  _css() {
    return `<style>
      ha-card{padding:14px;}
      .rooms{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
      .chip{border:1px solid var(--divider-color);border-radius:999px;padding:5px 11px;font-size:13px;cursor:pointer;background:transparent;color:var(--primary-text-color)}
      .chip.on{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:var(--primary-color)}
      .head{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:6px}
      .head b{font-size:16px}.head span{font-size:12px;opacity:.65}
      .row{display:grid;grid-template-columns:26px 1fr;gap:8px;align-items:center;margin:4px 0}
      .dl{font-size:12px;opacity:.75}.dl.today{opacity:1;font-weight:700;color:var(--primary-color)}
      .track{position:relative;height:32px;border-radius:8px;background:rgba(127,127,127,.13);cursor:copy;touch-action:manipulation}
      .blk{position:absolute;top:3px;bottom:3px;border-radius:6px;color:#fff;font-size:11px;font-weight:700;line-height:26px;padding-left:5px;white-space:nowrap;overflow:hidden;cursor:pointer;box-sizing:border-box}
      .blk.sel{outline:2px solid var(--primary-text-color);outline-offset:1px}
      .scale{position:relative;height:14px;font-size:10px;opacity:.55}
      .scale span{position:absolute;transform:translateX(-50%)}
      .hint{font-size:12px;opacity:.65;margin:8px 0 0}
      .ed{margin-top:12px;padding:12px;border-radius:12px;background:rgba(127,127,127,.10)}
      .ed h4{margin:0 0 10px;font-size:14px}
      .f{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
      .f label{font-size:11px;opacity:.7;display:block;margin-bottom:3px}
      .f input{width:100%;box-sizing:border-box;font-size:16px;padding:8px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color)}
      .btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
      .btn{border:none;border-radius:8px;padding:8px 12px;font-size:13px;font-weight:600;cursor:pointer;background:rgba(127,127,127,.18);color:var(--primary-text-color)}
      .btn.p{background:var(--primary-color);color:var(--text-primary-color,#fff)}
      .btn.d{background:#e03131;color:#fff}
      .copy{margin-top:10px;font-size:12px;opacity:.8;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
      .msg{margin-top:8px;font-size:12px}
      .msg.err{color:#e03131}
    </style>`;
  }

  _renderHead() {
    const el = this.shadowRoot && this.shadowRoot.querySelector(".head span");
    if (el) el.textContent = `Komfort ${fmt(this._comfort ?? "–")}° · Nacht ${fmt(this._night ?? "–")}°`;
  }

  _render() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const rooms = this._config.rooms.map((r, i) =>
      `<button class="chip ${i === this._room ? "on" : ""}" data-room="${i}">${r.name}</button>`).join("");
    let h = this._css() + `<ha-card><div class="rooms">${rooms}</div>`;
    h += `<div class="head"><b>${this._r.name}</b><span>Komfort ${fmt(this._comfort ?? "–")}° · Nacht ${fmt(this._night ?? "–")}°</span></div>`;
    if (!this._plan) {
      h += `<div class="msg err">${this._msg || "Zeitplan " + this._r.schedule + " nicht gefunden"}</div></ha-card>`;
      this.shadowRoot.innerHTML = h; this._bind(); return;
    }
    h += `<div class="row"><span></span><div class="scale">${[0, 6, 12, 18, 24].map((x) =>
      `<span style="left:${x / 24 * 100}%;${x === 0 ? "transform:none" : x === 24 ? "transform:translateX(-100%)" : ""}">${String(x).padStart(2, "0")}</span>`).join("")}</div></div>`;
    const today = (new Date().getDay() + 6) % 7;
    const comfort = this._comfort;
    DAYS.forEach((d, di) => {
      let blk = "";
      this._blocks(d).forEach((b, bi) => {
        const t = b.temp ?? comfort ?? 20;
        const w = (b.to - b.from) / 14.4;
        const sel = this._edit && this._edit.day === di && this._edit.idx === bi ? "sel" : "";
        blk += `<div class="blk ${sel}" data-day="${di}" data-idx="${bi}" title="${hhmm(b.from)}–${hhmm(b.to)}"
          style="left:${b.from / 14.4}%;width:${w}%;background:${col(t)}">${w > 8 ? fmt(t) + "°" + (b.temp == null ? "" : "") : ""}</div>`;
      });
      h += `<div class="row"><span class="dl ${di === today ? "today" : ""}">${DN[di]}</span><div class="track" data-day="${di}">${blk}</div></div>`;
    });
    h += `<div class="hint">Balken antippen = ändern · freie Stelle antippen = neuer Zeitraum · außerhalb der Balken gilt Nacht.</div>`;
    if (this._edit) h += this._editor();
    if (this._msg) h += `<div class="msg ${this._msgErr ? "err" : ""}">${this._msg}</div>`;
    h += `</ha-card>`;
    this.shadowRoot.innerHTML = h;
    this._bind();
  }

  _editor() {
    const e = this._edit;
    const neu = e.idx == null;
    return `<div class="ed"><h4>${DN[e.day]} · ${neu ? "neuer Zeitraum" : "Zeitraum ändern"}</h4>
      <div class="f">
        <div><label>Von</label><input id="from" type="time" step="900" value="${hhmm(e.from)}"></div>
        <div><label>Bis</label><input id="to" type="time" step="900" value="${e.to >= 1440 ? "00:00" : hhmm(e.to)}"></div>
        <div><label>Temperatur °C</label><input id="temp" type="number" inputmode="decimal" step="0.5" min="10" max="26"
          placeholder="Komfort ${fmt(this._comfort ?? "")}" value="${e.temp ?? ""}"></div>
      </div>
      <div class="hint">Temperatur leer lassen = Komforttemperatur des Raums. „Bis 00:00“ = bis Mitternacht.</div>
      <div class="btns">
        <button class="btn p" data-act="save">Übernehmen</button>
        ${neu ? "" : `<button class="btn d" data-act="del">Löschen</button>`}
        <button class="btn" data-act="cancel">Abbrechen</button>
      </div>
      <div class="copy">Ganzen Tag ${DN[e.day]} kopieren auf:
        <button class="btn" data-copy="wd">Mo–Fr</button>
        <button class="btn" data-copy="we">Sa–So</button>
        <button class="btn" data-copy="all">alle Tage</button>
      </div></div>`;
  }

  _bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-room]").forEach((b) => b.addEventListener("click", () => {
      this._room = Number(b.dataset.room); this._edit = null; this._msg = ""; this._render();
    }));
    root.querySelectorAll(".blk").forEach((b) => b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const di = Number(b.dataset.day), bi = Number(b.dataset.idx);
      const x = this._blocks(DAYS[di])[bi];
      this._edit = { day: di, idx: bi, from: x.from, to: x.to, temp: x.temp };
      this._msg = ""; this._render();
    }));
    root.querySelectorAll(".track").forEach((t) => t.addEventListener("click", (ev) => {
      const r = t.getBoundingClientRect();
      const di = Number(t.dataset.day);
      let m = Math.round(((ev.clientX - r.left) / r.width) * 1440 / 30) * 30;
      m = Math.max(0, Math.min(1380, m));
      // bis zum nächsten Block, höchstens 2 h
      const next = this._blocks(DAYS[di]).find((b) => b.from > m);
      const end = Math.min(m + 120, next ? next.from : 1440, 1440);
      this._edit = { day: di, idx: null, from: m, to: Math.max(end, m + 30), temp: null };
      this._msg = ""; this._render();
    }));
    root.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => this._act(b.dataset.act)));
    root.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => this._copy(b.dataset.copy)));
  }

  _readForm() {
    const q = (id) => this.shadowRoot.getElementById(id).value;
    const from = toMin(q("from") || "00:00");
    let to = toMin(q("to") || "00:00"); if (to === 0) to = 1440;
    const tv = q("temp").trim().replace(",", ".");
    const temp = tv === "" ? null : Number(tv);
    if (!(to > from)) throw new Error("„Bis“ muss nach „Von“ liegen.");
    if (temp != null && (isNaN(temp) || temp < 5 || temp > 28)) throw new Error("Temperatur 5–28 °C.");
    return { from, to, temp: temp == null ? null : Math.round(temp * 2) / 2 };
  }

  async _act(a) {
    if (a === "cancel") { this._edit = null; this._msg = ""; this._render(); return; }
    const e = this._edit; const day = DAYS[e.day];
    let blocks = this._blocks(day);
    if (a === "del") {
      blocks.splice(e.idx, 1);
    } else {
      let nb;
      try { nb = this._readForm(); } catch (err) { this._msg = err.message; this._msgErr = true; this._render(); return; }
      if (e.idx != null) blocks.splice(e.idx, 1);
      const clash = blocks.find((b) => nb.from < b.to && nb.to > b.from);
      if (clash) {
        this._msg = `Überschneidet sich mit ${hhmm(clash.from)}–${hhmm(clash.to)}. Bitte Zeiten anpassen.`;
        this._msgErr = true; this._render(); return;
      }
      blocks.push(nb);
    }
    await this._save({ [day]: blocks });
  }

  async _copy(which) {
    const src = this._blocks(DAYS[this._edit.day]);
    const target = which === "wd" ? DAYS.slice(0, 5) : which === "we" ? DAYS.slice(5) : DAYS;
    const upd = {}; target.forEach((d) => { upd[d] = src.map((b) => ({ ...b })); });
    await this._save(upd, `kopiert auf ${which === "wd" ? "Mo–Fr" : which === "we" ? "Sa–So" : "alle Tage"}`);
  }

  async _save(changed, what) {
    const p = this._plan;
    const msg = { type: "schedule/update", schedule_id: p.id, name: p.name };
    if (p.icon) msg.icon = p.icon;
    DAYS.forEach((d) => {
      const bl = changed[d] ? changed[d] : this._blocks(d);
      msg[d] = bl.sort((a, b) => a.from - b.from).map((b) => {
        const o = { from: hhmm(b.from) + ":00", to: (b.to >= 1440 ? "24:00" : hhmm(b.to)) + ":00" };
        if (b.temp != null) o.data = { temperature: b.temp };
        return o;
      });
    });
    try {
      const res = await this._hass.callWS(msg);
      this._plans[p.id] = res && res.id ? res : { ...p, ...msg };
      this._edit = null; this._msgErr = false;
      this._msg = "Gespeichert ✓" + (what ? " – " + what : "");
    } catch (err) {
      this._msgErr = true;
      this._msg = "Nicht gespeichert: " + (err.message || err.code || err);
    }
    this._render();
  }
}

customElements.define("heizklima-plan-card", HeizklimaPlanCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "heizklima-plan-card", name: "Heizklima Wochenplan", description: "Zeiten und Temperaturen je Raum direkt in der Wochenansicht bearbeiten" });
