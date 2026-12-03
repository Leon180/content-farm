// Programmatic 2D puppet renderer (WebGL2): meshes + additive keyforms + rigid deformer chain.
// Same frame protocol as the Live2D/VRM presenter pages: window.ready / window.loadError,
// window.paramIds, window.renderFrame({t, params}) -> image data URL.
// Query: ?puppet=bundle/puppet.json&width=1080&height=1920&framing=upper|full&bg=#rrggbb&format=png|jpeg
// Live mode: add &track=track.json&audio=voice.wav to play a precomputed performance with its audio.
// The maths mirrors content_farm/puppet/evaluate.py (tested in Python).

const q = new URLSearchParams(location.search);
const W = Number(q.get("width") || 1080);
const H = Number(q.get("height") || 1920);
const FRAMING = q.get("framing") || "upper";
const BG = q.get("bg") || "";
const FORMAT = q.get("format") === "jpeg" ? "image/jpeg" : "image/png";
const PUPPET_URL = q.get("puppet") || "bundle/puppet.json";

const canvas = document.createElement("canvas");
canvas.width = W;
canvas.height = H;
document.body.appendChild(canvas);
const gl = canvas.getContext("webgl2", {
  alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true, stencil: true, antialias: true,
});

const VS = `#version 300 es
in vec2 aPos; in vec2 aUv; uniform vec4 uView; out vec2 vUv;
void main() {
  vUv = aUv;
  gl_Position = vec4((aPos.x - uView.x) / (uView.z - uView.x) * 2.0 - 1.0,
                     1.0 - (aPos.y - uView.y) / (uView.w - uView.y) * 2.0, 0.0, 1.0);
}`;
const FS = `#version 300 es
precision mediump float;
in vec2 vUv; uniform sampler2D uTex; uniform float uAlpha; uniform float uMask; out vec4 color;
void main() {
  vec4 c = texture(uTex, vUv);
  if (uMask > 0.5 && c.a < 0.5) discard;
  color = c * uAlpha;
}`;

function compile(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}

function program() {
  const p = gl.createProgram();
  gl.attachShader(p, compile(gl.VERTEX_SHADER, VS));
  gl.attachShader(p, compile(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`texture failed: ${url}`));
    img.src = url;
  });
}

function uploadTexture(img) {
  const tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return tex;
}

function fitView(rect, aspect) {
  // grow the framing rect so it matches the canvas aspect, keeping its centre
  let [x0, y0, x1, y1] = rect;
  const w = x1 - x0, h = y1 - y0, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  if (w / h < aspect) { const nw = h * aspect; x0 = cx - nw / 2; x1 = cx + nw / 2; }
  else { const nh = w / aspect; y0 = cy - nh / 2; y1 = cy + nh / 2; }
  return [x0, y0, x1, y1];
}

async function gpuLayer(prog, base, layer) {
  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const pos = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, pos);
  gl.bufferData(gl.ARRAY_BUFFER, layer.vertices.length * 4, gl.DYNAMIC_DRAW);
  const aPos = gl.getAttribLocation(prog, "aPos");
  gl.enableVertexAttribArray(aPos);
  gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
  const uv = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, uv);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(layer.uvs), gl.STATIC_DRAW);
  const aUv = gl.getAttribLocation(prog, "aUv");
  gl.enableVertexAttribArray(aUv);
  gl.vertexAttribPointer(aUv, 2, gl.FLOAT, false, 0, 0);
  const idx = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idx);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(layer.indices), gl.STATIC_DRAW);
  gl.bindVertexArray(null);
  const tex = uploadTexture(await loadImage(base + layer.texture));
  return {
    ...layer, vao, pos, tex, count: layer.indices.length,
    rest: new Float32Array(layer.vertices), posed: new Float32Array(layer.vertices.length),
  };
}

const SWING = "@swing";   // per-layer pose-change sweep (0 = arm back at the down pose, 1 = as drawn)

function makeReader(puppet, params) {
  return (name) => {
    if (params && name in params) return params[name];
    if (name === SWING) return 1;
    const spec = puppet.params[name];
    return spec ? spec[1] : 0;
  };
}

function applyKeyforms(out, layer, value) {
  for (const k of layer.keyforms) {
    const keys = k.keys, last = keys.length - 1;
    const v = Math.min(Math.max(value(k.param), keys[0]), keys[last]);
    let i = 0;
    while (i < last - 1 && v >= keys[i + 1]) i++;
    const t = (v - keys[i]) / (keys[i + 1] - keys[i]);
    const a = k.offsets[i], b = k.offsets[i + 1];
    if (a) for (let j = 0; j < out.length; j++) out[j] += a[j] * (1 - t);
    if (b) for (let j = 0; j < out.length; j++) out[j] += b[j] * t;
  }
}

function applyDeformer(out, d, value) {
  if (d.rotate) {
    const ang = value(d.rotate[0]) * d.rotate[1] * Math.PI / 180;
    const c = Math.cos(ang), s = Math.sin(ang), [px, py] = d.pivot;
    for (let j = 0; j < out.length; j += 2) {
      const rx = out[j] - px, ry = out[j + 1] - py;
      out[j] = px + rx * c - ry * s;
      out[j + 1] = py + rx * s + ry * c;
    }
  }
  for (const [name, axis, scale] of d.translate) {
    const off = value(name) * scale, o = axis === "x" ? 0 : 1;
    for (let j = o; j < out.length; j += 2) out[j] += off;
  }
}

function deform(state, layer, value) {
  const out = layer.posed;
  out.set(layer.rest);
  applyKeyforms(out, layer, value);
  let d = state.deformers[layer.deformer];
  while (d) {
    applyDeformer(out, d, value);
    d = d.parent ? state.deformers[d.parent] : null;
  }
}

function opacity(rules, value) {
  return (rules || []).reduce((acc, rule) => acc * ruleValue(rule, value), 1);
}

function ruleValue(rule, value) {
  const vals = rule.params.map(value);
  const x = rule.combine === "min" ? Math.min(...vals) : Math.max(...vals);
  const { keys, values } = rule;
  if (x <= keys[0]) return values[0];
  for (let i = 1; i < keys.length; i++) {
    if (x <= keys[i]) return values[i - 1] + (values[i] - values[i - 1]) * (x - keys[i - 1]) / (keys[i] - keys[i - 1]);
  }
  return values[values.length - 1];
}

const ease = (p) => p * p * (3 - 2 * p);
const clamp01 = (x) => Math.min(Math.max(x, 0), 1);

function switchState(state, sw, best, t) {
  let st = state.switchState[sw.id];
  const jumped = !st || t < st.lastT || t - st.lastT > 0.5;   // seek or still frames: switch instantly
  if (!st || (jumped && best !== st.current)) {
    st = state.switchState[sw.id] = { current: best, from: null, since: t, lastT: t };
  } else if (best !== st.current) {
    st.from = st.current;
    st.current = best;
    st.since = t;
  }
  st.lastT = t;
  return st;
}

function switchDraws(state, sw, value, t) {
  // A pose change passes through the rest pose: the old arm swings down and fades out at the end of
  // phase 1, then the new arm fades in early in phase 2 while it swings up. Returns [id, alpha, swing].
  const v = value(sw.param);
  let best = sw.options[0];
  for (const o of sw.options) if (Math.abs(o[0] - v) < Math.abs(best[0] - v)) best = o;
  const st = switchState(state, sw, best[1], t);
  const rest = sw.options[0][1];
  if (!st.from) return [[st.current, 1, 1]];
  const phase1 = st.from !== rest ? sw.fade : 0;
  const phase2 = st.current !== rest ? sw.fade : 0;
  const e = t - st.since;
  if (e < phase1) {
    const p = e / phase1;
    return [[rest, 1, 1], [st.from, clamp01((1 - p) / 0.35), 1 - ease(p)]];
  }
  if (e - phase1 < phase2) {
    const p = (e - phase1) / phase2;
    return [[rest, 1, 1], [st.current, clamp01(p / 0.35), ease(p)]];
  }
  st.from = null;
  return [[st.current, 1, 1]];
}

function drawMesh(state, layer, alpha, mask) {
  gl.bindVertexArray(layer.vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, layer.pos);
  gl.bufferSubData(gl.ARRAY_BUFFER, 0, layer.posed);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, layer.tex);
  gl.uniform1f(state.u.alpha, alpha);
  gl.uniform1f(state.u.mask, mask ? 1 : 0);
  gl.drawElements(gl.TRIANGLES, layer.count, gl.UNSIGNED_INT, 0);
}

function drawLayer(state, layer, alpha) {
  if (alpha <= 0.001) return;
  if (!layer.clip) { drawMesh(state, layer, alpha, false); return; }
  const base = state.byId[layer.clip];
  gl.enable(gl.STENCIL_TEST);
  gl.clear(gl.STENCIL_BUFFER_BIT);
  gl.stencilFunc(gl.ALWAYS, 1, 0xff);
  gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
  gl.colorMask(false, false, false, false);
  drawMesh(state, base, 1, true);
  gl.colorMask(true, true, true, true);
  gl.stencilFunc(gl.EQUAL, 1, 0xff);
  gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
  drawMesh(state, layer, alpha, false);
  gl.disable(gl.STENCIL_TEST);
}

function planSwitches(state, value, t) {
  // per switch: the layers to draw this frame with their alpha and swing
  const plans = {};
  for (const sw of Object.values(state.switches)) {
    const covered = Math.max(0, ...(sw.overrides || []).map((id) => opacity(state.byId[id].opacity, value)));
    plans[sw.id] = covered >= 0.999 ? [] : switchDraws(state, sw, value, t);   // a full override hides it
  }
  return plans;
}

function draw(state, t, params) {
  const value = makeReader(state.puppet, params);
  const plans = planSwitches(state, value, t);
  const swing = {};
  for (const plan of Object.values(plans)) {
    for (const [id, , s] of plan) for (const l of [state.byId[id], ...(state.members[id] || [])]) swing[l.id] = s;
  }
  for (const layer of state.layers) {
    deform(state, layer, layer.id in swing ? (n) => (n === SWING ? swing[layer.id] : value(n)) : value);
  }
  const bg = BG ? BG.replace("#", "").match(/../g).map((h) => parseInt(h, 16) / 255) : null;
  gl.viewport(0, 0, W, H);
  gl.clearColor(bg ? bg[0] : 0, bg ? bg[1] : 0, bg ? bg[2] : 0, bg ? 1 : 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
  gl.useProgram(state.prog);
  gl.uniform4fv(state.u.view, state.view);
  const doneSwitches = new Set();
  for (const layer of state.layers) {
    if (layer.switch) {
      if (doneSwitches.has(layer.switch)) continue;
      doneSwitches.add(layer.switch);
      for (const [id, w] of plans[layer.switch]) {
        for (const l of [state.byId[id], ...(state.members[id] || [])]) drawLayer(state, l, w * opacity(l.opacity, value));
      }
      continue;
    }
    if (layer.member_of) continue;   // drawn with its switch option above
    drawLayer(state, layer, opacity(layer.opacity, value));
  }
}

async function load() {
  const res = await fetch(PUPPET_URL);
  if (!res.ok) throw new Error(`${PUPPET_URL}: HTTP ${res.status}`);
  const puppet = await res.json();
  if (puppet.version !== 1) throw new Error(`unsupported puppet version ${puppet.version}`);
  const base = PUPPET_URL.slice(0, PUPPET_URL.lastIndexOf("/") + 1);
  const prog = program();
  const layers = await Promise.all(puppet.layers.map((l) => gpuLayer(prog, base, l)));
  const rect = puppet.framing[FRAMING] || [0, 0, puppet.canvas[0], puppet.canvas[1]];
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  return {
    puppet, prog, layers, view: fitView(rect, W / H), switchState: {},
    byId: Object.fromEntries(layers.map((l) => [l.id, l])),
    members: layers.reduce((acc, l) => (l.member_of ? { ...acc, [l.member_of]: [...(acc[l.member_of] || []), l] } : acc), {}),
    deformers: Object.fromEntries(puppet.deformers.map((d) => [d.id, d])),
    switches: Object.fromEntries(puppet.switches.map((s) => [s.id, s])),
    u: {
      view: gl.getUniformLocation(prog, "uView"), alpha: gl.getUniformLocation(prog, "uAlpha"),
      mask: gl.getUniformLocation(prog, "uMask"), tex: gl.getUniformLocation(prog, "uTex"),
    },
  };
}

async function startLive(state, trackUrl, audioUrl) {
  // play a precomputed performance in real time, synced to the audio clock
  const track = await (await fetch(trackUrl)).json();
  const audio = new Audio(audioUrl);
  const names = Object.keys(track.params);
  const frameAt = (i) => Object.fromEntries(names.map((n) => [n, track.params[n][Math.min(i, track.n - 1)]]));
  const button = document.createElement("button");
  button.textContent = "▶ play";
  button.style.cssText = "position:fixed;top:12px;left:12px;font-size:20px;z-index:2";
  document.body.appendChild(button);
  canvas.style.cssText = "height:100vh;width:auto;display:block;margin:auto";
  draw(state, 0, frameAt(0));
  button.onclick = () => {
    audio.currentTime = 0;
    audio.play();
    const tick = () => {
      const t = audio.currentTime;
      draw(state, t, frameAt(Math.floor(t * track.fps)));
      if (!audio.ended) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
}

load().then((state) => {
  window.paramIds = Object.keys(state.puppet.params);
  window.renderFrame = ({ t, params }) => {
    draw(state, t, params);
    return canvas.toDataURL(FORMAT, 0.92);
  };
  window.ready = true;
  if (q.get("track") && q.get("audio")) startLive(state, q.get("track"), q.get("audio"));
}).catch((err) => {
  window.loadError = String(err && err.stack || err);
  console.error(err);
});
