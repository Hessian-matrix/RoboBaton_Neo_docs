import * as THREE from '../three.module.js';
import data from './scene-data.js?v=dc3d22d743ab';
import { loadRoom, lightRoom } from './scene.js?v=980929486bb8';

const { shots, layout } = data;
const blocks = layout.map(([x, y, hw, hh, a]) => ({ x, y, hw, hh, c: Math.cos(a), s: Math.sin(a) }));
const $ = (id) => document.getElementById(id);
const ui = $('ui'),
  stage = $('viewport'),
  canvas = $('view'),
  rail = $('rail');
const num = (i) => String(i + 1).padStart(2, '0');
const v3 = (...p) => new THREE.Vector3(...p);
const toWorld = ([x, y, z]) => v3(x, z, -y);
const { clamp } = THREE.MathUtils;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(68, 1, 0.032, 78);
const mapCam = new THREE.OrthographicCamera(-10, 10, 10, -10, 0.1, 100);
const english = document.documentElement.lang === 'en';
const tr = (zh, en) => (english ? en : zh);
const shotName = (s) => (english ? s.en : s.name);
const player = { x: 0, y: 0 },
  keys = new Set(),
  pad = { x: 0, y: 0 },
  pointers = new Map(),
  pins = [];
let renderer, roof, bot, yaw, pitch, fov, orbit, tilt, span, pinSpacing;
let ready = false,
  at = 0,
  mode = 'shots',
  dirty = true,
  running = false,
  last = 0,
  timer = 0;
const mapFocus = v3(0.46, 0.45, 0.54);
const modes = ['shots', 'walk', 'chase', 'map'];

function makeBot() {
  const chassis = new THREE.Group(),
    metal = new THREE.MeshStandardMaterial({ color: 0x29394c, metalness: 0.38, roughness: 0.32 }),
    body = new THREE.MeshStandardMaterial({ color: 0xe1e8eb, roughness: 0.35 }),
    black = new THREE.MeshStandardMaterial({ color: 0x101a21 }),
    mint = new THREE.MeshStandardMaterial({ color: 0x2bb99d, emissive: 0x32dfbf, emissiveIntensity: 0.72 }),
    amber = new THREE.MeshStandardMaterial({ color: 0xfe9547 });
  function part(g, m, x, y, z, angle = 0) {
    const o = new THREE.Mesh(g, m);
    o.position.set(x, y, z);
    o.rotation.z = angle;
    chassis.add(o);
    return o;
  }
  function c(y, r, h, m) {
    part(new THREE.CylinderGeometry(r, r, h, 32), m, 0, y, 0);
  }
  c(0.086, 0.167, 0.108, metal);
  c(0.158, 0.146, 0.058, body);
  c(0.186, 0.148, 0.014, mint);
  c(0.2, 0.136, 0.017, metal);
  c(0.257, 0.063, 0.1, metal);
  c(0.337, 0.128, 0.103, body);
  c(0.375, 0.129, 0.028, black);
  c(0.402, 0.091, 0.025, metal);
  c(0.418, 0.066, 0.012, mint);
  for (const s of [-1, 1]) {
    part(new THREE.CylinderGeometry(0.058, 0.058, 0.043, 20), black, s * 0.14, 0.058, 0, Math.PI / 2);
    part(new THREE.SphereGeometry(0.011, 12, 8), mint, s * 0.048, 0.373, -0.12);
    part(new THREE.BoxGeometry(0.027, 0.014, 0.013), amber, s * 0.057, 0.122, 0.154);
  }
  const shadow = part(
    new THREE.CircleGeometry(0.18, 32),
    new THREE.MeshBasicMaterial({ color: 0x141a21, transparent: true, opacity: 0.24 }),
    0,
    0.013,
    0
  );
  shadow.rotation.x = -Math.PI / 2;
  scene.add(chassis);
  return chassis;
}
function blocked(x, y, r = 0.166) {
  if (x < -5.65 + r || x > 6.85 - r || y > 5.68 - r || y < -6.73 + r || (x > 5.04 - r && y < 0.95 + r))
    return true;
  for (const b of blocks) {
    const dx = x - b.x,
      dy = y - b.y;
    const du = Math.abs(dx * b.c + dy * b.s) - b.hw,
      dv = Math.abs(-dx * b.s + dy * b.c) - b.hh;
    if (du >= r || dv >= r) continue;
    if (du <= 0 || dv <= 0 || du * du + dv * dv < r * r) return true;
  }
  return false;
}
function resize() {
  const w = stage.clientWidth,
    h = stage.clientHeight;
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.65, Math.sqrt(2360000 / (w * h))));
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  pinSpacing = innerWidth > 760 ? 35 : 27;
  refresh();
}
function refresh() {
  dirty = true;
  if (!running && ready) {
    running = true;
    requestAnimationFrame(frame);
  }
}
function walk(dt) {
  const key = (a, b) => Number(keys.has(a) || keys.has(b));
  let x = key('d', 'arrowright') - key('a', 'arrowleft') + pad.x,
    y = key('w', 'arrowup') - key('s', 'arrowdown') + pad.y;
  if (!x && !y) return false;
  if (blocked(player.x, player.y)) {
    home();
    return false;
  }
  const len = Math.max(1, Math.hypot(x, y)),
    speed = ((keys.has('shift') ? 2.24 : 1.32) * dt) / len;
  x *= speed;
  y *= speed;
  const u = player.x + x * Math.sin(yaw) + y * Math.cos(yaw),
    v = player.y - x * Math.cos(yaw) + y * Math.sin(yaw);
  if (!blocked(u, player.y)) player.x = u;
  if (!blocked(player.x, v)) player.y = v;
  return true;
}
function projectMap() {
  // Fit the cutaway between the header and camera rail, even in a short iframe.
  const compact = innerWidth <= 780 || innerHeight <= 580;
  const top = ui.hidden ? 0 : compact ? 65 : 82;
  let bottom = compact ? 83 : 110;
  if (innerWidth <= 540) bottom = 140;
  if (innerHeight <= 425) bottom = 62;
  if (ui.hidden) bottom = 0;
  const scale = span / Math.max(1, Math.min(innerWidth - 12, (innerHeight - top - bottom) * 1.1));
  const center = (innerHeight + top - bottom) / 2;
  mapCam.top = center * scale;
  mapCam.bottom = (center - innerHeight) * scale;
  mapCam.left = -innerWidth * scale / 2;
  mapCam.right = -mapCam.left;
  mapCam.updateProjectionMatrix();
  mapCam.position
    .set(32 * Math.sin(orbit) * Math.cos(tilt), 32 * Math.sin(tilt), 32 * Math.cos(orbit) * Math.cos(tilt))
    .add(mapFocus);
  mapCam.lookAt(mapFocus);
  mapCam.updateMatrixWorld();
  const pts = shots.map((s) => {
    const p = toWorld(s.position);
    p.y = 1.19;
    p.project(mapCam);
    return [(p.x + 1) * 0.5 * innerWidth, (1 - p.y) * 0.5 * innerHeight];
  });
  for (let k = 0; k < 16; k++)
    for (let i = 0; i < pts.length; i++)
      for (let j = 0; j < i; j++) {
        const a = pts[i],
          b = pts[j],
          dx = a[0] - b[0],
          dy = a[1] - b[1],
          d = Math.hypot(dx, dy) || 0.001;
        if (d >= pinSpacing) continue;
        const t = ((pinSpacing - d) * 0.508) / d;
        a[0] += dx * t;
        a[1] += dy * t;
        b[0] -= dx * t;
        b[1] -= dy * t;
      }
  for (let j = 0; j < pins.length; j++) {
    const [x, y] = pts[j];
    pins[j].style.left = x + 'px';
    pins[j].style.top = y + 'px';
    pins[j].hidden = y < top + 10 || y > innerHeight - bottom - 10 || x < 14 || x > innerWidth - 14;
  }
}
function render() {
  roof.visible = mode !== 'map';
  bot.visible = mode === 'chase';
  if (mode === 'map') {
    projectMap();
    renderer.render(scene, mapCam);
    return;
  }
  const x = player.x,
    y = player.y,
    dx = Math.cos(yaw),
    dy = Math.sin(yaw);
  if (mode === 'chase') {
    bot.position.set(x, 0.004, -y);
    bot.rotation.y = yaw - Math.PI / 2;
    let d = 0.05;
    for (; d < 1.62; d += 0.047) if (blocked(x - d * dx, y - d * dy, 0.079)) break;
    d = Math.max(0.039, d - 0.055);
    const ahead = Math.min(0.46, d * 0.44),
      height = 0.36 + Math.sin(pitch + 0.26) * Math.min(0.85, d * 0.57);
    camera.position.set(x - d * dx, 1.02 + 0.32 * d, -y + d * dy);
    camera.lookAt(x + dx * ahead, height, -y - dy * ahead);
  } else {
    camera.position.set(x, mode === 'walk' ? 1.53 : shots[at].position[2], -y);
    camera.lookAt(x + dx * Math.cos(pitch), camera.position.y + Math.sin(pitch), -y - dy * Math.cos(pitch));
  }
  camera.fov = clamp(fov + (camera.aspect < 1 ? 14 * (1 - camera.aspect) : 0), 28, 90);
  camera.updateProjectionMatrix();
  renderer.render(scene, camera);
}
function frame(ms) {
  const dt = last ? clamp((ms - last) * 0.001, 0, 0.065) : 0.016;
  last = ms;
  const moving = (mode === 'walk' || mode === 'chase') && walk(dt);
  if (dirty || moving) {
    render();
    dirty = false;
    canvas.dataset.mode = mode;
    canvas.dataset.view = String(at);
    canvas.dataset.frame = String(renderer.info.render.frame);
  }
  running = !!moving;
  if (running) requestAnimationFrame(frame);
  else last = 0;
}
function tourStatus(active) {
  const button = $('tour'),
    label = active ? tr('停止', 'Stop') : tr('导览', 'Tour');
  button.setAttribute('aria-label', label);
  button.title = label;
  button.querySelector('span').textContent = label;
  button.querySelector('use').setAttribute('href', active ? '#pause' : '#play');
  button.classList.toggle('running', active);
}
function stop() {
  clearInterval(timer);
  timer = 0;
  tourStatus(false);
}
function home() {
  const s = shots[at],
    p = s.position,
    t = s.target;
  player.x = p[0];
  player.y = p[1];
  yaw = Math.atan2(t[1] - p[1], t[0] - p[0]);
  pitch = Math.atan2(t[2] - p[2], Math.hypot(t[1] - p[1], t[0] - p[0]));
  fov = s.fov;
  if (mode === 'map') {
    orbit = (-139 * Math.PI) / 180;
    tilt = 1.01;
    span = 19.4;
  }
  if (mode === 'chase') {
    pitch = -0.24;
    fov = 68;
  }
  if (mode === 'walk') {
    pitch = -0.135;
    fov = 68;
  }
  refresh();
}
function jump(index, newMode = 'shots', tour = false) {
  if (!tour) stop();
  keys.clear();
  at = (index + shots.length) % shots.length;
  const carried = (mode === 'chase' && newMode === 'walk') || (mode === 'walk' && newMode === 'chase');
  mode = newMode;
  const s = shots[at];
  $('stick').onpointerup();
  const roaming = mode === 'walk' || mode === 'chase';
  $('counter').textContent = roaming
    ? tr('自由漫游', 'FREE ROAM')
    : mode === 'map' ? tr('俯视', 'MAP') : num(at) + ' / ' + shots.length;
  $('en').textContent = tr('机器人实验室', 'Robotics lab');
  $('place').textContent = {
    shots: shotName(s),
    walk: tr('第一人称', 'First person'),
    chase: tr('机器人跟随', 'Robot view'),
    map: tr('空间总览', 'Floor overview'),
  }[mode];
  $('hint').textContent = {
    shots: tr(
      '拖动环视　·　滚轮变焦　·　← → 切换机位',
      'Drag to look around  ·  Scroll to zoom  ·  ← → Views'
    ),
    walk: tr('W A S D 移动　·　拖动转向　·　R 复位', 'WASD to walk  ·  Drag to turn  ·  R to reset'),
    chase: tr('W A S D 驾驶　·　拖动转向　·　R 复位', 'WASD to drive  ·  Drag to turn  ·  R to reset'),
    map: tr('拖动旋转　·　滚轮缩放　·　点编号进入', 'Drag to rotate  ·  Select a number to enter'),
  }[mode];
  $('mapPins').hidden = mode !== 'map';
  $('stick').hidden = !roaming;
  for (const b of $('modes').children) b.setAttribute('aria-pressed', b.dataset.mode === mode);
  for (let i = 0; i < shots.length; i++) {
    rail.children[i].setAttribute('aria-pressed', !roaming && i === at);
    pins[i].setAttribute('aria-pressed', i === at);
  }
  const tile = rail.children[at];
  rail.scrollLeft = tile.offsetLeft - (rail.clientWidth - tile.offsetWidth) / 2;
  document.documentElement.dataset.browse = mode;
  if (window !== window.top) {
    // file:// review pages have opaque origins. Only public camera state is sent.
    parent.postMessage({ view: at + 1, mode }, location.protocol === 'file:' ? '*' : location.origin);
  } else if (location.protocol !== 'file:') {
    const address = new URL(location.href);
    address.searchParams.set('shot', at + 1);
    if (mode === 'shots') address.searchParams.delete('mode');
    else address.searchParams.set('mode', mode);
    if (address.href !== location.href) history.replaceState(null, '', address);
  }
  if (carried) {
    pitch = mode === 'chase' ? -0.24 : -0.13;
    refresh();
  } else home();
}
function changeZoom(delta) {
  stop();
  if (mode === 'map') span = clamp(span + delta * 0.21, 6.8, 29);
  else fov = clamp(fov + delta, 29, 85);
  refresh();
}
function turn(x, y) {
  stop();
  if (mode === 'map') {
    orbit -= x * 0.006;
    tilt = clamp(tilt + y * 0.005, 0.36, 1.55);
  } else {
    const a = (fov * Math.PI) / 180 / innerHeight;
    yaw += x * a;
    pitch = clamp(pitch + y * a, mode === 'chase' ? -0.6 : -1.47, mode === 'chase' ? 0.44 : 1.47);
  }
  refresh();
}
function controls() {
  shots.forEach((shot, index) => {
    const name = shotName(shot);
    const tile = document.createElement('button');
    tile.className = 'tile';
    tile.setAttribute('aria-label', name);
    tile.title = name;
    tile.style.backgroundPosition = `${((index % 4) * 100) / 3}% ${(Math.floor(index / 4) * 100) / 3}%`;
    const caption = document.createElement('span');
    caption.textContent = name;
    tile.append(caption);
    const pin = document.createElement('button');
    pin.className = 'pin';
    pin.setAttribute('aria-label', name);
    pin.textContent = num(index);
    tile.onclick = pin.onclick = () => jump(index);
    rail.append(tile);
    pins.push(pin);
    $('mapPins').append(pin);
  });
  rail.onwheel = (e) => {
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
      e.preventDefault();
      rail.scrollLeft += e.deltaY;
    }
  };
  for (const btn of $('modes').children) btn.onclick = () => jump(at, btn.dataset.mode);

  $('plus').onclick = () => changeZoom(-7);
  $('minus').onclick = () => changeZoom(7);
  $('reset').onclick = () => {
    stop();
    home();
  };
  $('next').onclick = () => jump(at + 1);
  $('prev').onclick = () => jump(at - 1);
  $('tour').onclick = () => {
    if (timer) {
      stop();
      return;
    }
    jump(0);
    tourStatus(true);
    timer = setInterval(() => {
      if (at === shots.length - 1) {
        stop();
        return;
      }
      jump(at + 1, 'shots', true);
    }, 4300);
  };
  $('help').onclick = () => {
    stop();
    $('manual').showModal();
  };
  $('close').onclick = () => $('manual').close();
  $('full').onclick = () =>
    document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
  document.addEventListener('fullscreenchange', () => {
    const label = document.fullscreenElement ? tr('退出全屏', 'Exit fullscreen') : tr('全屏', 'Fullscreen');
    $('full').setAttribute('aria-label', label);
    $('full').title = label;
  });
  if (!document.fullscreenEnabled) $('full').hidden = true;
  $('show').onclick = $('hide').onclick = () => {
    $('show').hidden = ui.hidden;
    ui.hidden = !ui.hidden;
    if (mode === 'map') refresh();
  };
  let gap = 0;
  canvas.onpointerdown = (e) => {
    stage.focus({ preventScroll: true });
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, [e.clientX, e.clientY]);
    gap = 0;
  };
  canvas.onpointerup = canvas.onpointercancel = (e) => {
    pointers.delete(e.pointerId);
    gap = 0;
  };
  canvas.onpointermove = (e) => {
    if (!pointers.has(e.pointerId)) return;
    const [x, y] = pointers.get(e.pointerId);
    pointers.set(e.pointerId, [e.clientX, e.clientY]);
    if (pointers.size === 1) turn(e.clientX - x, e.clientY - y);
    else {
      const [a, b] = pointers.values(),
        distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (gap) changeZoom((gap - distance) * 0.19);
      gap = distance;
    }
  };
  canvas.onwheel = (e) => {
    e.preventDefault();
    changeZoom(clamp(e.deltaY, -160, 160) * 0.045);
  };
  const stick = $('stick');
  function steer(e) {
    const r = stick.getBoundingClientRect(),
      x = (e.clientX - r.left - r.width / 2) / (r.width * 0.32),
      y = (e.clientY - r.top - r.height * 0.5) / (r.width * 0.32),
      n = Math.max(1, Math.hypot(x, y));
    pad.x = x / n;
    pad.y = -y / n;
    stick.firstElementChild.style.transform = `translate(${pad.x * r.width * 0.31}px,${-pad.y * r.width * 0.31}px)`;
    refresh();
  }
  stick.onpointerdown = (e) => {
    stick.setPointerCapture(e.pointerId);
    steer(e);
  };
  stick.onpointermove = (e) => {
    if (stick.hasPointerCapture(e.pointerId)) steer(e);
  };
  stick.onpointercancel = stick.onpointerup = () => {
    stick.firstElementChild.style.transform = '';
    pad.x = pad.y = 0;
  };
  window.onkeydown = (e) => {
    if (!ready || $('manual').open || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (!e.repeat) {
      if (k >= '1' && k <= '4' && k.length === 1) jump(at, modes[Number(k) - 1]);
      if (k === 'f' && document.fullscreenEnabled) $('full').click();
      if (k === 'r') $('reset').click();
      if (k === 'h' || (k === 'escape' && ui.hidden)) $('hide').click();
      if (k === '?') $('help').click();
      if ((mode === 'shots' || mode === 'map') && (k === 'arrowleft' || k === 'arrowright'))
        jump(at + (k === 'arrowright' ? 1 : -1));
    }
    if (['a', 'd', 's', 'w', 'shift', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(k)) {
      e.preventDefault();
      if (mode === 'shots' && ['w', 'a', 's', 'd'].includes(k)) {
        const q = [pitch, yaw];
        jump(at, 'walk');
        [pitch, yaw] = q;
      }
      keys.add(k);
      refresh();
    }
  };
  window.onkeyup = (e) => keys.delete(e.key.toLowerCase());
  window.onblur = () => {
    keys.clear();
    pointers.clear();
    stick.onpointerup();
  };
  window.onresize = resize;
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
  });
  canvas.addEventListener('webglcontextlost', () =>
    fail(tr('图形上下文已中断，请重新加载', 'Graphics context lost. Reload the scene.'))
  );
}

function fail(message) {
  ready = false;
  stop();
  $('load').hidden = false;
  $('loadingStatus').textContent = message;
  document.querySelector('progress').hidden = true;
  $('retry').hidden = false;
  $('retry').onclick = () => location.reload();
}
function step(percent, message) {
  $('loadingStatus').textContent = message;
  document.querySelector('progress').value = percent;
}
async function init() {
  if (!window.DecompressionStream || !window.createImageBitmap) {
    fail(tr('请用新版浏览器打开三维漫游。', 'Use an up-to-date browser for the 3D tour.'));
    return;
  }
  const context = canvas.getContext('webgl2', {
    antialias: true,
    alpha: true,
    powerPreference: 'high-performance',
  });
  if (!context) {
    fail(
      tr(
        '无法开启 WebGL 2，请检查浏览器硬件加速设置。',
        'WebGL 2 is unavailable. Enable hardware acceleration in your browser.'
      )
    );
    return;
  }
  renderer = new THREE.WebGLRenderer({ canvas, context, antialias: true, alpha: true });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.06;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setClearColor(0x182631, 0);
  const lab = await loadRoom(
    renderer,
    data,
    (fraction) =>
      step(8 + 65 * fraction, `${tr('载入三维场景', 'Loading scene')} · ${Math.floor(fraction * 100)}%`),
    () => step(76, tr('准备模型与材质', 'Preparing the scene'))
  );
  roof = lab.roof;
  scene.add(lab.room);
  step(83, tr('设置光照', 'Setting up lighting'));
  lightRoom(scene, renderer);
  bot = makeBot();
  controls();
  resize();
  const query = new URLSearchParams(location.search);
  const shot = Number(query.get('shot'));
  const requestedMode = query.get('mode');
  jump(
    Number.isInteger(shot) && shot > 0 && shot <= shots.length ? shot - 1 : 0,
    modes.includes(requestedMode) ? requestedMode : 'shots'
  );
  step(91, tr('生成实时画面', 'Rendering the first view'));
  await renderer.compileAsync(scene, camera);
  ready = true;
  frame(performance.now());
  $('load').hidden = true;
  stage.focus({ preventScroll: true });
}
init().catch((error) => {
  console.error(error);
  fail(tr('无法载入完整场景，请重新加载。', 'Could not load the complete scene. Please reload.'));
});
