/**
 * NativeReplayCam custom Lovelace card.
 *
 * Two tabs:
 *  - 直播 (live): a grid of WebRTC/HLS stream tiles, a push-to-talk button per
 *    tile, plus optional switch / button entities for actions (light, unlock…).
 *  - 回放 (playback): pick a camera and time window, browse recording segments
 *    on a timeline and play them back with speed control.
 *
 * Configuration (YAML):
 *   type: custom:nativereplaycam-card
 *   title: 摄像头
 *   entities:
 *     - camera.front_door
 *     - camera.back_door
 *   switches: [light.porch]     # optional
 *   buttons: [button.unlock]    # optional
 *   hls_js_url: https://.../hls.min.js   # optional, Chrome/Edge HLS shim
 *
 * This is a zero-dependency ES module: no bundler, no framework.
 */
const HLS_JS_URL_DEFAULT = 'https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js';
const TALK_CHUNK_SAMPLES = 800; // 100 ms at 8 kHz -> one WS message

/* ------------------------------------------------------------------ utils */

function bytesToBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

function floatToPcm16(samples) {
  const bytes = new Uint8Array(samples.length * 2);
  for (let i = 0; i < samples.length; i++) {
    let s = samples[i];
    s = s < -1 ? -1 : s > 1 ? 1 : s;
    const v = Math.round(s < 0 ? s * 0x8000 : s * 0x7fff);
    bytes[i * 2] = v & 0xff;
    bytes[i * 2 + 1] = (v >> 8) & 0xff;
  }
  return bytes;
}

class Resampler {
  constructor(inputRate, outputRate) {
    this.ratio = inputRate / outputRate;
    this.buffer = new Float32Array(0);
  }

  push(data) {
    const merged = new Float32Array(this.buffer.length + data.length);
    merged.set(this.buffer);
    merged.set(data, this.buffer.length);

    const out = [];
    let index = 0;
    while (true) {
      const pos = index * this.ratio;
      if (pos + 1 > merged.length) break;
      const i0 = Math.floor(pos);
      const i1 = Math.min(i0 + 1, merged.length - 1);
      const frac = pos - i0;
      out.push(merged[i0] * (1 - frac) + merged[i1] * frac);
      index += 1;
    }
    const consumed = Math.floor(index * this.ratio);
    this.buffer = merged.subarray(consumed);
    return Float32Array.from(out);
  }
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = src;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error(`Failed to load ${src}`));
    document.head.appendChild(script);
  });
}

async function loadHls(url) {
  if (window.Hls) return window.Hls;
  await loadScript(url);
  return window.Hls;
}

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith('on')) {
        node.addEventListener(key.slice(2), value);
      } else if (value !== null && value !== undefined && value !== false) {
        node.setAttribute(key, value === true ? '' : value);
      }
    }
  }
  for (const child of children || []) {
    node.append(child);
  }
  return node;
}

function localDateTime(offsetHours) {
  const date = new Date(Date.now() + offsetHours * 3600 * 1000);
  const pad = (n) => String(n).padStart(2, '0');
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}

/* ------------------------------------------------------------------- card */

class NativeReplayCamCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = null;
    this._hass = null;
    this._rendered = false;
    this._tab = 'live';
    this._players = new Map();
    this._talk = null;
    this._playback = null;
  }

  static getConfigElement() {
    return document.createElement('nativereplaycam-card-editor');
  }

  static getStubConfig() {
    return { entities: [] };
  }

  setConfig(config) {
    this._config = {
      hls_js_url: HLS_JS_URL_DEFAULT,
      ...config,
    };
    if (!Array.isArray(this._config.entities)) {
      throw new Error('NativeReplayCam card requires an "entities" list');
    }
    if (this._rendered) {
      this._teardownPlayers();
      this._render();
    }
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._rendered) {
      this._render();
    }
    this._refresh();
  }

  getCardSize() {
    return 4 + (this._config?.entities?.length || 0);
  }

  /* ------------------------------------------------------------- render */

  _render() {
    this.shadowRoot.textContent = '';
    this._rendered = true;

    this.shadowRoot.append(
      el('style', null, [
        document.createTextNode(`
          :host { display: block; }
          .card { background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: 12px; padding: 16px; color: var(--primary-text-color, #212121); }
          .header { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
          .header .title { font-size: 18px; font-weight: 500; flex: 1; }
          .tabs { display: flex; gap: 8px; margin-bottom: 12px; }
          .tabs button { border: 1px solid var(--divider-color, #ddd); background: none; border-radius: 8px; padding: 6px 14px; cursor: pointer; color: inherit; }
          .tabs button.active { background: var(--primary-color, #03a9f4); color: #fff; border-color: transparent; }
          .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
          .tile { position: relative; border-radius: 10px; overflow: hidden; background: #000; }
          .tile video { width: 100%; aspect-ratio: 16/9; display: block; object-fit: contain; }
          .tile .bar { display: flex; align-items: center; gap: 8px; padding: 6px 8px; background: rgba(0,0,0,.55); color: #fff; }
          .tile .name { flex: 1; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
          .talk { border: 1px solid #fff8; background: rgba(255,255,255,.15); color: #fff; border-radius: 8px; padding: 4px 12px; cursor: pointer; user-select: none; touch-action: none; }
          .talk.talking { background: #e53935; border-color: transparent; }
          .entities { margin-top: 12px; display: flex; flex-wrap: wrap; gap: 8px; }
          .entity-btn { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--divider-color, #ddd); border-radius: 8px; padding: 6px 10px; cursor: pointer; background: none; color: inherit; }
          .entity-btn.on { background: var(--primary-color, #03a9f4); color: #fff; border-color: transparent; }
          .row { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
          .row label { font-size: 13px; opacity: .7; }
          .row input, .row select { background: var(--card-background-color, #fff); color: inherit; border: 1px solid var(--divider-color, #ddd); border-radius: 6px; padding: 5px 8px; }
          .timeline { position: relative; height: 44px; background: var(--divider-color, #eee); border-radius: 6px; margin: 12px 0; overflow: hidden; }
          .timeline .seg { position: absolute; top: 6px; bottom: 6px; background: var(--primary-color, #03a9f4); border-radius: 4px; cursor: pointer; opacity: .85; }
          .timeline .seg:hover { opacity: 1; }
          .playback { margin-top: 8px; }
          .playback video { width: 100%; border-radius: 8px; background: #000; }
          .controls { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
          .controls button { border: 1px solid var(--divider-color, #ddd); background: none; border-radius: 8px; padding: 6px 12px; cursor: pointer; color: inherit; }
          .controls button.active { background: var(--primary-color, #03a9f4); color: #fff; border-color: transparent; }
          .hint { font-size: 12px; opacity: .6; margin-top: 8px; }
        `),
      ]),
    );

    const card = el('div', { class: 'card' });
    const title = this._config.title || 'NativeReplayCam';
    const header = el('div', { class: 'header' }, [
      el('span', { class: 'title' }, [title]),
    ]);
    const tabs = el('div', { class: 'tabs' }, [
      el('button', { class: 'tab active', onclick: () => this._showTab('live') }, ['直播']),
      el('button', { class: 'tab', onclick: () => this._showTab('playback') }, ['回放']),
    ]);

    this._livePanel = this._buildLivePanel();
    this._playbackPanel = this._buildPlaybackPanel();
    this._playbackPanel.style.display = 'none';

    card.append(header, tabs, this._livePanel, this._playbackPanel);
    this.shadowRoot.append(card);
    this._refresh();
  }

  _buildLivePanel() {
    const grid = el('div', { class: 'grid' });
    for (const entityId of this._config.entities) {
      const video = el('video', {
        autoplay: true,
        muted: true,
        playsinline: true,
      });
      const talkBtn = el('button', { class: 'talk' }, ['对讲']);
      talkBtn.addEventListener('pointerdown', (event) => {
        talkBtn.setPointerCapture(event.pointerId);
        talkBtn.classList.add('talking');
        this._startTalk(entityId);
      });
      const endTalk = () => {
        talkBtn.classList.remove('talking');
        this._stopTalk();
      };
      talkBtn.addEventListener('pointerup', endTalk);
      talkBtn.addEventListener('pointercancel', endTalk);
      const tile = el('div', { class: 'tile' }, [
        video,
        el('div', { class: 'bar' }, [
          el('span', { class: 'name' }, [entityId]),
          talkBtn,
        ]),
      ]);
      grid.append(tile);
      this._players.set(entityId, { video, started: false, pc: null, hls: null });
    }

    const entityButtons = el('div', { class: 'entities' });
    const panel = el('div', { class: 'live' }, [grid, entityButtons]);
    this._entityButtons = entityButtons;
    return panel;
  }

  _buildPlaybackPanel() {
    const entitySelect = el('select');
    const startInput = el('input', { type: 'datetime-local', value: localDateTime(-24) });
    const endInput = el('input', { type: 'datetime-local', value: localDateTime(0) });
    const searchBtn = el('button', { onclick: () => this._searchRecordings() }, ['搜索']);
    const timeline = el('div', { class: 'timeline' });
    const video = el('video', { controls: false, playsinline: true });

    const playBtn = el('button', { onclick: () => video.play() }, ['▶ 播放']);
    const pauseBtn = el('button', { onclick: () => video.pause() }, ['⏸ 暂停']);
    const stopBtn = el('button', { onclick: () => this._stopPlayback() }, ['⏹ 停止']);
    const speedBtns = [0.5, 1, 2, 4].map((rate) =>
      el('button', { class: 'speed', onclick: () => this._setSpeed(rate) }, [`${rate}x`]),
    );
    const controls = el('div', { class: 'controls' }, [
      playBtn,
      pauseBtn,
      stopBtn,
      ...speedBtns,
    ]);
    const hint = el('div', { class: 'hint' }, ['选择时间段后点“搜索”，再点击时间轴上的录像片段播放。']);

    const panel = el('div', { class: 'playback' }, [
      el('div', { class: 'row' }, [el('label', null, ['摄像机']), entitySelect]),
      el('div', { class: 'row' }, [el('label', null, ['开始']), startInput, el('label', null, ['结束']), endInput, searchBtn]),
      timeline,
      el('div', { class: 'playback' }, [video, controls, hint]),
    ]);

    this._playback = {
      entitySelect,
      startInput,
      endInput,
      timeline,
      video,
      recordings: [],
      hls: null,
      window: null,
    };
    return panel;
  }

  _showTab(tab) {
    this._tab = tab;
    const tabs = this.shadowRoot.querySelectorAll('.tabs .tab');
    tabs[0].classList.toggle('active', tab === 'live');
    tabs[1].classList.toggle('active', tab === 'playback');
    this._livePanel.style.display = tab === 'live' ? '' : 'none';
    this._playbackPanel.style.display = tab === 'playback' ? '' : 'none';
    if (tab === 'live') {
      this._refresh();
    }
  }

  /* -------------------------------------------------------------- refresh */

  _refresh() {
    if (!this._hass || !this._rendered) return;
    this._refreshPlayers();
    this._refreshEntityButtons();
    this._refreshPlaybackSelect();
  }

  _refreshPlayers() {
    for (const entityId of this._config.entities) {
      const player = this._players.get(entityId);
      if (!player || player.started) continue;
      if (!this._hass.states[entityId]) continue;
      player.started = true;
      this._startPlayer(entityId, player);
    }
  }

  async _startPlayer(entityId, player) {
    try {
      player.pc = await this._startWebRtc(entityId);
    } catch (error) {
      console.warn('NativeReplayCam: WebRTC failed, falling back to HLS', error);
      try {
        await this._startHls(entityId, player.video);
      } catch (error2) {
        console.error('NativeReplayCam: HLS fallback failed', error2);
        player.started = false;
      }
    }
  }

  async _startWebRtc(entityId) {
    const pc = new RTCPeerConnection();
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.addTransceiver('audio', { direction: 'recvonly' });
    pc.ontrack = (event) => {
      const video = this._players.get(entityId)?.video;
      if (video && event.streams && event.streams[0]) {
        video.srcObject = event.streams[0];
      }
    };
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    const result = await this._hass.connection.sendMessage({
      type: 'camera/web_rtc_offer',
      entity_id: entityId,
      offer: offer.sdp,
    });
    await pc.setRemoteDescription({ type: 'answer', sdp: result.answer });
    return pc;
  }

  async _startHls(entityId, video) {
    const result = await this._hass.connection.sendMessage({
      type: 'camera/stream',
      entity_id: entityId,
      format: 'hls',
    });
    if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = result.url;
      return;
    }
    const Hls = await loadHls(this._config.hls_js_url);
    if (!Hls.isSupported()) {
      throw new Error('HLS is not supported by this browser');
    }
    const hls = new Hls();
    hls.loadSource(result.url);
    hls.attachMedia(video);
    this._players.get(entityId).hls = hls;
  }

  /* ------------------------------------------------------------ entities */

  _refreshEntityButtons() {
    const switches = this._config.switches || [];
    const buttons = this._config.buttons || [];
    this._entityButtons.textContent = '';

    for (const entityId of switches) {
      const state = this._hass.states[entityId];
      const btn = el('button', {
        class: `entity-btn${state && state.state === 'on' ? ' on' : ''}`,
        onclick: () => this._hass.callService('switch', 'toggle', { entity_id: entityId }),
      }, [`💡 ${entityId}`]);
      this._entityButtons.append(btn);
    }
    for (const entityId of buttons) {
      const btn = el('button', {
        class: 'entity-btn',
        onclick: () => this._hass.callService('button', 'press', { entity_id: entityId }),
      }, [`🔘 ${entityId}`]);
      this._entityButtons.append(btn);
    }
  }

  _refreshPlaybackSelect() {
    const select = this._playback.entitySelect;
    const previous = select.value;
    select.textContent = '';
    for (const entityId of this._config.entities) {
      select.append(el('option', { value: entityId }, [entityId]));
    }
    if (previous && this._config.entities.includes(previous)) {
      select.value = previous;
    }
  }

  /* ----------------------------------------------------------------- talk */

  async _startTalk(entityId) {
    const channel = this._hass.states[entityId]?.attributes?.channel || 1;
    try {
      await this._hass.callService('nativereplaycam', 'start_talk', {
        entity_id: entityId,
      });
    } catch (error) {
      console.error('NativeReplayCam: start_talk failed', error);
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new AudioContext();
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      const resampler = new Resampler(ctx.sampleRate, 8000);
      let pending = [];

      const flush = () => {
        if (pending.length === 0) return;
        const pcm = floatToPcm16(Float32Array.from(pending.flat()));
        pending = [];
        this._hass.connection
          .sendMessage({
            type: 'nativereplaycam/talk_audio',
            entity_id: entityId,
            channel,
            data: bytesToBase64(pcm),
          })
          .catch((error) => console.error('NativeReplayCam: talk_audio failed', error));
      };

      processor.onaudioprocess = (event) => {
        const input = event.inputBuffer.getChannelData(0);
        const downsampled = resampler.push(input);
        if (downsampled.length === 0) return;
        pending.push(...downsampled);
        if (pending.length >= TALK_CHUNK_SAMPLES) {
          flush();
        }
      };

      source.connect(processor);
      processor.connect(ctx.destination);

      this._talk = {
        entityId,
        ctx,
        source,
        processor,
        stream,
        flush,
        timer: setInterval(flush, 100),
      };
    } catch (error) {
      console.error('NativeReplayCam: microphone unavailable', error);
      await this._hass.callService('nativereplaycam', 'stop_talk', { entity_id: entityId });
    }
  }

  async _stopTalk() {
    if (!this._talk) return;
    const { entityId, ctx, source, processor, stream, flush, timer } = this._talk;
    this._talk = null;
    clearInterval(timer);
    flush();
    try {
      processor.disconnect();
      source.disconnect();
      await ctx.close();
      stream.getTracks().forEach((track) => track.stop());
    } catch (error) {
      console.warn('NativeReplayCam: mic cleanup failed', error);
    }
    await this._hass.callService('nativereplaycam', 'stop_talk', { entity_id: entityId });
  }

  /* ------------------------------------------------------------ playback */

  async _searchRecordings() {
    const entityId = this._playback.entitySelect.value;
    const start = new Date(this._playback.startInput.value);
    const end = new Date(this._playback.endInput.value);
    if (!entityId || Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
      return;
    }
    const result = await this._hass.connection.sendMessage({
      type: 'nativereplaycam/replay_search',
      entity_id: entityId,
      start_time: start.toISOString(),
      end_time: end.toISOString(),
    });
    this._playback.recordings = result.recordings || [];
    this._playback.window = { start, end };
    this._renderTimeline();
  }

  _renderTimeline() {
    const { recordings, timeline, window } = this._playback;
    timeline.textContent = '';
    const span = window.end.getTime() - window.start.getTime() || 1;
    for (const rec of recordings) {
      const start = new Date(rec.start_time).getTime();
      const end = new Date(rec.end_time).getTime();
      const left = Math.max(0, (start - window.start.getTime()) / span) * 100;
      const width = Math.max(1, Math.min(100, (end - start) / span * 100));
      timeline.append(
        el('div', {
          class: 'seg',
          style: `left:${left}%;width:${width}%`,
          title: rec.description || `${rec.start_time} — ${rec.end_time}`,
          onclick: () => this._playRecording(rec),
        }),
      );
    }
  }

  async _playRecording(rec) {
    const entityId = this._playback.entitySelect.value;
    const result = await this._hass.connection.sendMessage({
      type: 'nativereplaycam/replay_play',
      entity_id: entityId,
      recording: rec,
    });
    await this._loadReplayHls(result.hls_url);
  }

  async _loadReplayHls(url) {
    const video = this._playback.video;
    this._stopHls();
    if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = url;
    } else {
      const Hls = await loadHls(this._config.hls_js_url);
      const hls = new Hls();
      hls.loadSource(url);
      hls.attachMedia(video);
      this._playback.hls = hls;
    }
    video.playbackRate = 1;
    video.play();
  }

  _setSpeed(rate) {
    this._playback.video.playbackRate = rate;
    this.shadowRoot.querySelectorAll('.controls .speed').forEach((btn) => {
      btn.classList.toggle('active', btn.textContent === `${rate}x`);
    });
  }

  _stopHls() {
    const video = this._playback.video;
    video.pause();
    video.removeAttribute('src');
    video.load();
    if (this._playback.hls) {
      this._playback.hls.destroy();
      this._playback.hls = null;
    }
  }

  _stopPlayback() {
    this._stopHls();
  }

  _teardownPlayers() {
    for (const player of this._players.values()) {
      if (player.pc) player.pc.close();
      if (player.hls) player.hls.destroy();
    }
    this._players.clear();
  }

  disconnectedCallback() {
    this._stopTalk();
    this._stopPlayback();
    this._teardownPlayers();
  }
}

if (!customElements.get('nativereplaycam-card')) {
  customElements.define('nativereplaycam-card', NativeReplayCamCard);
}

/* ------------------------------------------------------- config editor */

/**
 * Zero-dependency visual editor for the card config. HA opens it through the
 * card's static ``getConfigElement()``. It emits the standard
 * ``config-changed`` CustomEvent with ``detail.config`` on every edit.
 */
class NativeReplayCamCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._config = { entities: [] };
    this._hass = null;
    this._filled = false;
  }

  setConfig(config) {
    this._config = {
      title: '',
      entities: [],
      switches: [],
      buttons: [],
      hls_js_url: '',
      ...config,
    };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._filled) {
      this._filled = true;
      this._fillEntityOptions();
      this._renderLists();
    }
  }

  _notify() {
    this.dispatchEvent(
      new CustomEvent('config-changed', {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      }),
    );
  }

  _entityOptions(domain) {
    const registry = this._hass?.entities || this._hass?.states || {};
    return Object.keys(registry)
      .filter((entityId) => entityId.startsWith(`${domain}.`))
      .sort();
  }

  _field(label, input) {
    const wrapper = document.createElement('div');
    wrapper.className = 'field';
    wrapper.append(el('label', null, [label]), input);
    return wrapper;
  }

  _entitySelect(domain) {
    const select = el('select', { class: `picker-${domain}` });
    select.append(el('option', { value: '' }, ['— 选择 —']));
    for (const entityId of this._entityOptions(domain)) {
      select.append(el('option', { value: entityId }, [entityId]));
    }
    return select;
  }

  _render() {
    this.shadowRoot.textContent = '';
    this.shadowRoot.append(
      el('style', null, [
        document.createTextNode(`
          :host { display: block; }
          .field { margin-bottom: 12px; }
          .field label { display: block; font-size: 13px; opacity: .7; margin-bottom: 4px; }
          .field input, .field select { width: 100%; box-sizing: border-box; border: 1px solid var(--divider-color, #ddd); border-radius: 6px; padding: 6px 8px; background: var(--card-background-color, #fff); color: var(--primary-text-color, #212121); }
          .picker-row { display: flex; gap: 8px; margin-bottom: 6px; }
          .picker-row select { flex: 1; }
          .picker-row button, .item button { border: 1px solid var(--divider-color, #ddd); background: none; border-radius: 6px; padding: 4px 10px; cursor: pointer; color: inherit; }
          .items { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
          .item { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--divider-color, #ddd); border-radius: 8px; padding: 4px 8px; font-size: 13px; }
        `),
      ]),
    );

    const titleInput = el('input', { type: 'text', value: this._config.title || '' });
    titleInput.addEventListener('input', () => {
      this._config.title = titleInput.value;
      this._notify();
    });

    const hlsInput = el('input', { type: 'text', value: this._config.hls_js_url || '', placeholder: HLS_JS_URL_DEFAULT });
    hlsInput.addEventListener('input', () => {
      this._config.hls_js_url = hlsInput.value;
      this._notify();
    });

    this._pickers = {
      entities: this._buildPicker('entities', '摄像机 (camera)'),
      switches: this._buildPicker('switches', '开关 (switch)'),
      buttons: this._buildPicker('buttons', '按钮 (button)'),
    };

    this.shadowRoot.append(
      this._field('标题 (title)', titleInput),
      this._pickers.entities,
      this._pickers.switches,
      this._pickers.buttons,
      this._field('hls.js 地址 (留空用默认 CDN)', hlsInput),
    );

    this._renderLists();
    if (this._hass) this._fillEntityOptions();
  }

  _buildPicker(key, label) {
    const select = this._entitySelect(key);
    const addBtn = el('button', { onclick: () => this._addEntity(key, select) }, ['添加']);
    const row = el('div', { class: 'picker-row' }, [select, addBtn]);
    const items = el('div', { class: 'items' });
    const container = el('div', { class: 'field' }, [
      el('label', null, [label]),
      row,
      items,
    ]);
    container._items = items;
    return container;
  }

  _fillEntityOptions() {
    for (const key of ['entities', 'switches', 'buttons']) {
      const select = this._pickers[key].querySelector('select');
      const previous = select.value;
      select.textContent = '';
      select.append(el('option', { value: '' }, ['— 选择 —']));
      for (const entityId of this._entityOptions(key)) {
        select.append(el('option', { value: entityId }, [entityId]));
      }
      select.value = previous;
    }
  }

  _addEntity(key, select) {
    const value = select.value;
    if (!value) return;
    if (!this._config[key].includes(value)) {
      this._config[key].push(value);
      this._renderLists();
      this._notify();
    }
    select.value = '';
  }

  _removeEntity(key, entityId) {
    this._config[key] = this._config[key].filter((value) => value !== entityId);
    this._renderLists();
    this._notify();
  }

  _renderLists() {
    if (!this._pickers) return;
    for (const key of ['entities', 'switches', 'buttons']) {
      const container = this._pickers[key];
      container._items.textContent = '';
      for (const entityId of this._config[key] || []) {
        const item = el('div', { class: 'item' }, [
          document.createTextNode(entityId),
          el('button', { onclick: () => this._removeEntity(key, entityId) }, ['×']),
        ]);
        container._items.append(item);
      }
    }
  }
}

if (!customElements.get('nativereplaycam-card-editor')) {
  customElements.define('nativereplaycam-card-editor', NativeReplayCamCardEditor);
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: 'nativereplaycam-card',
  name: 'NativeReplayCam',
  description: 'Multi-brand camera live view, two-way talk and recording playback.',
});
