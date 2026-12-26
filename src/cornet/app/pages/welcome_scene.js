/* The welcome window's illustration: a cozy desk against a window onto a city at night, seen isometrically. welcomeScene(stage, opts)
   -> {set(state)} or null when there is no WebGL. The camera glides to each step's framing and the computer's screen (a canvas) shows
   what the step is about; on the last step it pulls back over the town around the room, then goes out and looks back at the window, the
   room's lights low and the computer's glow flickering a little. It draws only while something moves, slowly when idle, never while
   hidden, and cuts instead of flying (and holds the glow steady) when the person asked for reduced motion. Everything is made here from
   primitives: nothing is fetched. Needs THREE. */
function welcomeScene(stage, opts) {
  if (typeof THREE === 'undefined') return null;
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({antialias: true, alpha: true});
  } catch (e) { return null; }
  if (!renderer.getContext()) return null;
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const ACCENT = new THREE.Color(opts.dot || '#408cff');
  const OK = new THREE.Color('#5ee08a');
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.localClippingEnabled = true;
  renderer.domElement.setAttribute('aria-hidden', 'true');
  stage.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 120);

  // ---- materials and small builders
  const mats = {};
  function mat(hex, extra) {
    const key = hex + JSON.stringify(extra || {});
    if (!mats[key]) mats[key] = new THREE.MeshStandardMaterial(Object.assign({color: hex, roughness: 0.85, metalness: 0}, extra || {}));
    return mats[key];
  }
  function glow(hex) { return new THREE.MeshBasicMaterial({color: hex, toneMapped: false}); }
  function put(mesh, x, y, z, parent) {
    mesh.position.set(x, y, z);
    mesh.castShadow = mesh.receiveShadow = true;
    (parent || scene).add(mesh);
    return mesh;
  }
  function box(w, h, d, m, x, y, z, parent) { return put(new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m), x, y, z, parent); }
  const rounded = {};
  function rgeo(w, h, d, r) {   // a soft, rounded box: a rounded rectangle extruded with a bevel, centred
    const key = [w, h, d, r].join();
    if (rounded[key]) return rounded[key];
    r = Math.min(r, w / 2 - 0.001, h / 2 - 0.001);
    const b = Math.min(r * 0.6, d / 2 - 0.001), s = new THREE.Shape(), x = -w / 2 + b, y = -h / 2 + b, iw = w - 2 * b, ih = h - 2 * b, ir = Math.max(r - b, 0.001);
    s.moveTo(x + ir, y); s.lineTo(x + iw - ir, y); s.quadraticCurveTo(x + iw, y, x + iw, y + ir); s.lineTo(x + iw, y + ih - ir);
    s.quadraticCurveTo(x + iw, y + ih, x + iw - ir, y + ih); s.lineTo(x + ir, y + ih); s.quadraticCurveTo(x, y + ih, x, y + ih - ir);
    s.lineTo(x, y + ir); s.quadraticCurveTo(x, y, x + ir, y);
    const g = new THREE.ExtrudeGeometry(s, {depth: d - 2 * b, bevelEnabled: true, bevelThickness: b, bevelSize: b, bevelSegments: 3, curveSegments: 4});
    g.translate(0, 0, -(d - 2 * b) / 2);
    g.computeVertexNormals();
    return (rounded[key] = g);
  }
  function rbox(w, h, d, r, m, x, y, z, parent) { return put(new THREE.Mesh(rgeo(w, h, d, r), m), x, y, z, parent); }
  function cyl(rt, rb, h, m, x, y, z, parent, seg) { return put(new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, seg || 20), m), x, y, z, parent); }
  function canvas(w, h, draw) {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    draw(c.getContext('2d'), w, h);
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
    return t;
  }
  let seed = 7;
  function rnd() { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; }

  // ---- the room: a floor slab, a back wall with a big window, a left wall
  const WALL = mat('#514b74'), WALL2 = mat('#5a5480'), WOOD = mat('#8a5d44'), TRIM = mat('#e9dcc3');
  const WX0 = -2.15, WX1 = 1.75, WY0 = 1.2, WY1 = 3.3, WZ = -3.0, TOP = 3.9;
  box(6.3, 0.35, 6.3, mat('#6e4a38'), -0.15, -0.175, -0.15);
  box(6.0, 0.02, 6.0, mat('#9a6b4f'), 0, 0.01, 0);
  for (let i = 0; i < 9; i++) box(0.012, 0.022, 6.0, mat('#7c5541'), -2.7 + i * 0.66, 0.012, 0);   // floor boards
  box(WX0 + 3.25, TOP, 0.25, WALL, (-3.25 + WX0) / 2, TOP / 2, WZ - 0.125);
  box(3.0 - WX1, TOP, 0.25, WALL, (WX1 + 3.0) / 2, TOP / 2, WZ - 0.125);
  box(WX1 - WX0, WY0, 0.25, WALL, (WX0 + WX1) / 2, WY0 / 2, WZ - 0.125);
  box(WX1 - WX0, TOP - WY1, 0.25, WALL, (WX0 + WX1) / 2, (TOP + WY1) / 2, WZ - 0.125);
  box(0.25, TOP, 6.0, WALL2, -3.125, TOP / 2, 0);   // meets the back wall instead of overlapping it: two tops in one plane flicker
  box(6.0, 0.14, 0.04, TRIM, 0, 0.07, WZ + 0.02); box(0.04, 0.14, 6.0, TRIM, -2.98, 0.07, 0);   // skirting
  // the window frame, its cross bars and a sill: each stands 0.01 into the opening, so that no face of it lies in the plane of the wall's
  // own (coplanar faces of two materials z-fight: they shimmer in stripes as the camera sways)
  const FR = mat('#efe2c8');
  box(WX1 - WX0 + 0.16, 0.11, 0.32, FR, (WX0 + WX1) / 2, WY1 + 0.045, WZ - 0.1);
  box(WX1 - WX0 + 0.3, 0.08, 0.42, FR, (WX0 + WX1) / 2, WY0 - 0.03, WZ + 0.05);
  box(0.09, WY1 - WY0, 0.3, FR, WX0 - 0.035, (WY0 + WY1) / 2, WZ - 0.1);
  box(0.09, WY1 - WY0, 0.3, FR, WX1 + 0.035, (WY0 + WY1) / 2, WZ - 0.1);
  box(0.05, WY1 - WY0, 0.06, FR, (WX0 + WX1) / 2, (WY0 + WY1) / 2, WZ - 0.12);
  box(WX1 - WX0, 0.05, 0.06, FR, (WX0 + WX1) / 2, WY0 + (WY1 - WY0) * 0.62, WZ - 0.12);

  // ---- outside: sky, moon and two layers of city, cut to what the window shows (the cut follows the camera, so nothing spills past the room)
  const clip = [new THREE.Plane(), new THREE.Plane(), new THREE.Plane(), new THREE.Plane()];
  const BASE = dir(45, 33);
  const outside = [];
  function behind(mesh, wx, wy, depth) {   // `depth` behind the window, where the view through (wx, wy) meets it; mostly kept there as the camera turns
    mesh.userData.at = [wx, wy, depth]; outside.push(mesh); follow(mesh, BASE, 0);
    scene.add(mesh); return mesh;
  }
  function follow(mesh, v, k) {   // k: how much of the camera's turn the view outside follows (the rest is parallax)
    const a = mesh.userData.at, depth = a[2], v0 = BASE.clone().lerp(v, k), t = depth / -v0.z;
    mesh.position.set(a[0] + v0.x * t, a[1] + v0.y * t, WZ - 0.25 - depth);
  }
  function layer(w, h, tex, wx, wy, depth, transparent) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({map: tex, transparent: !!transparent, clippingPlanes: clip, toneMapped: false, depthWrite: !transparent}));
    return behind(m, wx, wy, depth);
  }
  layer(30, 26, canvas(16, 256, (g, w, h) => {
    const s = g.createLinearGradient(0, 0, 0, h);
    s.addColorStop(0, '#0f1230'); s.addColorStop(0.45, '#232457'); s.addColorStop(0.72, '#4a3b72'); s.addColorStop(0.86, '#7a5277'); s.addColorStop(1, '#2a2346');
    g.fillStyle = s; g.fillRect(0, 0, w, h);
  }), -0.2, 2.0, 9, true);
  const stars = layer(14, 10, canvas(512, 384, (g, w, h) => {
    for (let i = 0; i < 90; i++) { g.fillStyle = 'rgba(255,245,225,' + (0.25 + rnd() * 0.6) + ')'; g.beginPath(); g.arc(rnd() * w, rnd() * h * 0.8, rnd() * 1.3 + 0.3, 0, 7); g.fill(); }
  }), -0.2, 3.2, 7, true);
  layer(1.6, 1.6, canvas(256, 256, (g, w) => {
    const r = g.createRadialGradient(w / 2, w / 2, 10, w / 2, w / 2, w / 2);
    r.addColorStop(0, 'rgba(255,240,205,.55)'); r.addColorStop(0.25, 'rgba(255,225,190,.18)'); r.addColorStop(1, 'rgba(255,220,190,0)');
    g.fillStyle = r; g.fillRect(0, 0, w, w);
    g.fillStyle = '#fff2d2'; g.beginPath(); g.arc(w / 2, w / 2, 30, 0, 7); g.fill();
    g.fillStyle = 'rgba(214,196,170,.55)'; g.beginPath(); g.arc(w / 2 - 9, w / 2 - 6, 7, 0, 7); g.arc(w / 2 + 10, w / 2 + 9, 5, 0, 7); g.fill();
  }), 1.05, 2.85, 5, true);
  const blinkers = [];
  function city(body, lit, density, tall) {
    return canvas(1024, 512, (g, W, H) => {
      let x = 0;
      while (x < W) {
        const bw = 40 + rnd() * 70, bh = H * (0.25 + rnd() * tall), top = H - bh;
        g.fillStyle = body; g.fillRect(x, top, bw, bh);
        if (rnd() < 0.3) g.fillRect(x + bw * 0.3, top - 14, bw * 0.4, 14);   // a roof box
        for (let wy = top + 10; wy < H - 6; wy += 14) for (let wx = x + 7; wx < x + bw - 9; wx += 12) {
          if (rnd() < density) { g.fillStyle = lit[Math.floor(rnd() * lit.length)]; g.fillRect(wx, wy, 6, 7); }
        }
        x += bw + 3 + rnd() * 8;
      }
    });
  }
  const FAR = layer(14, 7, city('#302e60', ['rgba(255,214,150,.7)', 'rgba(190,210,255,.5)'], 0.22, 0.6), -0.2, 1.75, 4.2, true);
  const NEAR = layer(12, 6, city('#1e1c40', ['#ffcf86', '#ffb870', '#ffe2a8', '#9fd8ff'], 0.32, 0.4), -0.2, 1.25, 2.0, true);
  for (let i = 0; i < 7; i++) {   // a few lights that blink slowly: rooftop beacons and the odd window
    const red = i < 3, m = new THREE.Mesh(new THREE.CircleGeometry(red ? 0.035 : 0.03, 8), new THREE.MeshBasicMaterial({color: red ? '#ff5a5a' : '#ffd890', transparent: true, clippingPlanes: clip, toneMapped: false}));
    m.position.set((rnd() - 0.5) * 3.2, (red ? 0.2 : -0.4) + rnd() * 0.9, 0.01);
    (i % 2 ? FAR : NEAR).add(m);
    blinkers.push({m: m, speed: 0.35 + rnd() * 0.5, phase: rnd() * 6});
  }
  function updateClip() {   // four planes through the window's edges along the view: only what the window frames is drawn outside
    const v = camera.getWorldDirection(new THREE.Vector3());
    outside.forEach(m => follow(m, v, 0.75));
    const up = new THREE.Vector3(0, 1, 0), side = new THREE.Vector3(1, 0, 0);
    const n1 = new THREE.Vector3().crossVectors(v, up).normalize(), n2 = new THREE.Vector3().crossVectors(side, v).normalize();
    const mid = new THREE.Vector3((WX0 + WX1) / 2, (WY0 + WY1) / 2, WZ);
    const at = (n, p) => { const pl = new THREE.Plane().setFromNormalAndCoplanarPoint(n, p); if (pl.distanceToPoint(mid) < 0) pl.negate(); return pl; };
    clip[0].copy(at(n1, new THREE.Vector3(WX0 - 0.1, 0, WZ))); clip[1].copy(at(n1, new THREE.Vector3(WX1 + 0.1, 0, WZ)));
    clip[2].copy(at(n2, new THREE.Vector3(0, WY0 - 0.1, WZ))); clip[3].copy(at(n2, new THREE.Vector3(0, WY1 + 0.1, WZ)));
  }

  // ---- the desk and what is on it
  const DESK = mat('#b57e57'), DY = 0.98;
  rbox(3.7, 0.08, 1.45, 0.03, DESK, -0.2, DY - 0.04, -2.22);
  box(0.07, DY - 0.08, 1.3, mat('#9c6a48'), -1.95, (DY - 0.08) / 2, -2.22);
  rbox(0.75, DY - 0.08, 1.3, 0.03, mat('#a8734f'), 1.25, (DY - 0.08) / 2, -2.22);
  for (let i = 0; i < 3; i++) { box(0.62, 0.22, 0.02, mat('#c08b63'), 1.25, 0.18 + i * 0.27, -1.56); box(0.16, 0.03, 0.04, mat('#e6cfa8'), 1.25, 0.2 + i * 0.27, -1.54); }
  // the computer: a cute rounded retro monitor, its screen a canvas
  const pc = new THREE.Group(); pc.position.set(-0.25, DY, -2.42); pc.rotation.y = 0.16; scene.add(pc);
  const BODY = mat('#efe5cf', {roughness: 0.6});
  rbox(0.55, 0.08, 0.45, 0.04, BODY, 0, 0.04, 0, pc);
  rbox(1.12, 1.02, 0.78, 0.14, BODY, 0, 0.6, 0, pc);
  rbox(0.82, 0.7, 0.45, 0.16, mat('#e2d6bc', {roughness: 0.6}), 0, 0.62, -0.5, pc);
  rbox(0.92, 0.7, 0.04, 0.06, mat('#3a3a48'), 0, 0.7, 0.385, pc);
  box(0.34, 0.025, 0.02, mat('#2c2c36'), 0.18, 0.2, 0.395, pc);   // the floppy slot
  rbox(0.07, 0.07, 0.02, 0.03, glow('#7dff9e'), -0.4, 0.2, 0.395, pc);   // the power light
  const SW = 512, SH = 384, screenCanvas = document.createElement('canvas'); screenCanvas.width = SW; screenCanvas.height = SH;
  const sg = screenCanvas.getContext('2d'), screenTex = new THREE.CanvasTexture(screenCanvas); screenTex.colorSpace = THREE.SRGBColorSpace; screenTex.anisotropy = 8;
  const screen = put(new THREE.Mesh(new THREE.PlaneGeometry(0.82, 0.615), new THREE.MeshBasicMaterial({map: screenTex, toneMapped: false})), 0, 0.7, 0.41, pc);
  screen.castShadow = false;
  const note = put(new THREE.Mesh(new THREE.PlaneGeometry(0.15, 0.15), mat('#ffe27a')), 0.5, 1.07, 0.395, pc); note.rotation.z = -0.18;
  const note2 = put(new THREE.Mesh(new THREE.PlaneGeometry(0.13, 0.13), mat('#ff9fb4')), -0.52, 1.05, 0.395, pc); note2.rotation.z = 0.2;
  const screenLight = new THREE.PointLight(ACCENT.clone().lerp(new THREE.Color('#9fd0ff'), 0.6), 1.2, 3.2, 2);
  screenLight.position.set(0, 0.7, 0.7); pc.add(screenLight);
  // the keyboard: cream caps, the talk key in the accent colour
  const kb = new THREE.Group(); kb.position.set(-0.12, DY, -1.72); kb.rotation.y = 0.16; scene.add(kb);
  rbox(1.22, 0.06, 0.44, 0.04, mat('#ded2b8', {roughness: 0.6}), 0, 0.03, 0, kb);
  const capGeo = rgeo(0.072, 0.07, 0.04, 0.015), caps = new THREE.InstancedMesh(capGeo, mat('#f6efe0', {roughness: 0.55}), 64);
  caps.castShadow = caps.receiveShadow = true; kb.add(caps);
  let ci = 0;
  const dummy = new THREE.Object3D(), special = {};
  function cap(x, z, w, name) {
    if (name) {
      const m = rbox(0.072 * w, 0.07, 0.04, 0.015, new THREE.MeshStandardMaterial({color: '#f6efe0', roughness: 0.55, emissive: ACCENT, emissiveIntensity: 0}), x, 0.08, z, kb);
      m.rotation.x = -Math.PI / 2;
      special[name] = m; return;
    }
    dummy.position.set(x, 0.08, z); dummy.rotation.set(-Math.PI / 2, 0, 0); dummy.scale.set(w, 1, 1); dummy.updateMatrix();
    caps.setMatrixAt(ci++, dummy.matrix);
  }
  const P = 0.085, TALK = ACCENT.clone().lerp(new THREE.Color('#f6efe0'), 0.3);
  for (let i = 0; i < 13; i++) cap(-0.51 + i * P, -0.155, 1, i === 5 ? 'f5' : '');
  for (let r = 0; r < 3; r++) for (let i = 0; i < 12 - (r === 2 ? 1 : 0); i++) cap(-0.49 + r * 0.02 + i * P, -0.07 + r * P, 1);
  cap(-0.51, 0.185, 1); cap(-0.425, 0.185, 1); cap(-0.34, 0.185, 1, 'left'); cap(-0.245, 0.185, 1.25);
  cap(0.0, 0.185, 4.3); cap(0.245, 0.185, 1.25); cap(0.34, 0.185, 1, 'right'); cap(0.45, 0.185, 1); cap(0.535, 0.185, 1);
  caps.count = ci;
  // the mouse on its pad
  rbox(0.42, 0.012, 0.34, 0.04, mat('#3e5f6b'), 0.72, DY + 0.006, -1.7);
  const mouse = rbox(0.11, 0.06, 0.17, 0.05, BODY, 0.74, DY + 0.04, -1.7);
  // a desk lamp with a warm pool of light
  const lamp = new THREE.Group(); lamp.position.set(-1.55, DY, -2.62); scene.add(lamp);
  const LAMP = mat('#e9a65a', {roughness: 0.5});
  cyl(0.16, 0.18, 0.05, LAMP, 0, 0.025, 0, lamp);
  const a1 = cyl(0.022, 0.022, 0.75, LAMP, 0.08, 0.38, 0.12, lamp); a1.rotation.x = 0.35; a1.rotation.z = -0.2;
  const a2 = cyl(0.02, 0.02, 0.55, LAMP, 0.25, 0.85, 0.38, lamp); a2.rotation.z = -1.1;
  const shade = cyl(0.07, 0.2, 0.24, LAMP, 0.45, 0.88, 0.42, lamp, 24); shade.rotation.z = -0.5;
  cyl(0.06, 0.06, 0.02, glow('#fff1c9'), 0.5, 0.79, 0.42, lamp);
  const lampLight = new THREE.SpotLight('#ffbf7a', 9, 6, 0.95, 0.65, 1.6);
  lampLight.position.set(-1.0, DY + 0.82, -2.2); lampLight.target.position.set(-0.5, DY, -1.8);
  lampLight.castShadow = true; lampLight.shadow.mapSize.set(1024, 1024); lampLight.shadow.bias = -0.002; lampLight.shadow.radius = 4;
  scene.add(lampLight, lampLight.target);
  const warm = new THREE.PointLight('#ffb36b', 3.5, 7, 1.6); warm.position.set(-1.2, 2.2, -1.2); scene.add(warm);
  // books, a mug with steam, a plant, headphones, cables, notes
  [['#d9a441', 0.62, 0.44], ['#3d7a7a', 0.58, 0.4], ['#c46b78', 0.55, 0.42]].forEach((b, i) => {
    const m = rbox(b[1], 0.08, b[2], 0.015, mat(b[0]), -1.45 + i * 0.03, DY + 0.04 + i * 0.08, -1.78); m.rotation.y = i * 0.25 - 0.2;
  });
  const MUG = mat('#e07a5f', {roughness: 0.5});
  cyl(0.085, 0.075, 0.17, MUG, 0.62, DY + 0.085, -2.38);
  cyl(0.07, 0.07, 0.005, mat('#4a2c1f'), 0.62, DY + 0.165, -2.38);
  put(new THREE.Mesh(new THREE.TorusGeometry(0.05, 0.015, 8, 16), MUG), 0.71, DY + 0.09, -2.38);
  const steamTex = canvas(64, 64, (g, w) => { const r = g.createRadialGradient(32, 32, 2, 32, 32, 32); r.addColorStop(0, 'rgba(255,255,255,.55)'); r.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = r; g.fillRect(0, 0, w, w); });
  const keyGlow = new THREE.Sprite(new THREE.SpriteMaterial({map: steamTex, color: ACCENT, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0}));
  keyGlow.scale.setScalar(0.28); scene.add(keyGlow);
  const steam = [];
  for (let i = 0; i < 5; i++) { const s = new THREE.Sprite(new THREE.SpriteMaterial({map: steamTex, transparent: true, depthWrite: false, opacity: 0})); scene.add(s); steam.push(s); }
  const POT = mat('#c7684b');
  cyl(0.12, 0.09, 0.2, POT, 1.45, DY + 0.1, -2.62);
  const LEAF = [mat('#5f9a68'), mat('#4c8458'), mat('#79b07a')];
  for (let i = 0; i < 9; i++) {
    const l = put(new THREE.Mesh(new THREE.SphereGeometry(0.1, 10, 8), LEAF[i % 3]), 1.45, DY + 0.32, -2.62);
    const a = i / 9 * Math.PI * 2; l.scale.set(0.45, 1.3, 0.25); l.position.x += Math.cos(a) * 0.08; l.position.z += Math.sin(a) * 0.08; l.position.y += (i % 3) * 0.04;
    l.rotation.set(Math.sin(a) * 0.6, 0, -Math.cos(a) * 0.6);
  }
  const HP = mat('#2f3346', {roughness: 0.5});
  const band = put(new THREE.Mesh(new THREE.TorusGeometry(0.15, 0.022, 8, 20, Math.PI), HP), 1.08, DY + 0.03, -1.92); band.rotation.x = -Math.PI / 2; band.rotation.z = 0.5;
  [1, -1].forEach(k => cyl(0.07, 0.07, 0.05, mat('#e98a7a'), 1.08 + Math.cos(0.5) * 0.15 * k, DY + 0.03, -1.92 - Math.sin(0.5) * 0.15 * k));
  const cable = new THREE.CatmullRomCurve3([new THREE.Vector3(-0.3, DY + 0.5, -2.95), new THREE.Vector3(-0.5, DY - 0.2, -2.9), new THREE.Vector3(-0.8, 0.3, -2.85),
    new THREE.Vector3(-1.2, 0.02, -2.6), new THREE.Vector3(-1.8, 0.02, -2.75), new THREE.Vector3(-2.4, 0.3, -2.94)]);
  put(new THREE.Mesh(new THREE.TubeGeometry(cable, 40, 0.018, 6), mat('#2b2b38')), 0, 0, 0);
  [[WX1 + 0.3, 2.3, '#ffe27a', 0.1], [WX1 + 0.5, 2.05, '#9fe0c8', -0.15], [WX1 + 0.32, 1.8, '#ff9fb4', 0.05]].forEach(n => {
    const m = put(new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.2), mat(n[2])), n[0], n[1], WZ + 0.005); m.rotation.z = n[3];
  });
  // string lights across the top of the window
  const bulbs = new THREE.InstancedMesh(new THREE.SphereGeometry(0.035, 8, 6), glow('#ffd58a'), 16);
  for (let i = 0; i < 16; i++) {
    const t = i / 15; dummy.position.set(WX0 + 0.05 + t * (WX1 - WX0 - 0.1), WY1 - 0.08 - Math.sin(t * Math.PI * 3) ** 2 * 0.1, WZ + 0.08); dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1); dummy.updateMatrix();
    bulbs.setMatrixAt(i, dummy.matrix);
  }
  scene.add(bulbs);
  // a sleeping cat on the sill
  const cat = new THREE.Group(); cat.position.set(0.95, WY0, WZ + 0.12); cat.rotation.y = -0.75; scene.add(cat);
  const FUR = mat('#e8a35c'), catBody = put(new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 12), FUR), 0, 0.12, 0, cat); catBody.scale.set(1.25, 0.72, 0.85);
  put(new THREE.Mesh(new THREE.SphereGeometry(0.115, 14, 10), FUR), 0.21, 0.17, 0.07, cat);
  put(new THREE.Mesh(new THREE.SphereGeometry(0.06, 10, 8), mat('#f6e3c6')), 0.29, 0.14, 0.1, cat);
  [0.06, -0.06].forEach(z => { const e = put(new THREE.Mesh(new THREE.ConeGeometry(0.045, 0.1, 4), FUR), 0.22, 0.3, 0.07 + z, cat); e.rotation.x = z * 4; });
  const tail = put(new THREE.Mesh(new THREE.TorusGeometry(0.17, 0.035, 6, 14, Math.PI * 0.9), FUR), -0.05, 0.03, 0.1, cat); tail.rotation.x = -Math.PI / 2;
  // the chair, a rug, a floor plant, a shelf and a bit of mess
  const CH = mat('#3f6f73'), chair = new THREE.Group(); chair.position.set(-0.05, 0, -0.65); chair.rotation.y = 0.5; scene.add(chair);
  rbox(0.78, 0.12, 0.72, 0.08, CH, 0, 0.62, 0, chair);
  const back = rbox(0.72, 0.72, 0.1, 0.1, CH, 0, 1.08, 0.36, chair); back.rotation.x = -0.12;
  cyl(0.04, 0.04, 0.5, mat('#2b2b38'), 0, 0.32, 0, chair);
  cyl(0.32, 0.34, 0.05, mat('#2b2b38'), 0, 0.06, 0, chair, 5);
  const blanket = rbox(0.5, 0.05, 0.3, 0.03, mat('#e3b85c'), 0.1, 0.71, -0.05, chair); blanket.rotation.y = 0.4;
  const rug = put(new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.6, 0.02, 40), mat('#b45f55')), 0.3, 0.02, 0.1); rug.scale.set(1, 1, 0.7);
  put(new THREE.Mesh(new THREE.CylinderGeometry(1.25, 1.25, 0.022, 40), mat('#d58a6d')), 0.3, 0.025, 0.1).scale.set(1, 1, 0.7);
  cyl(0.24, 0.18, 0.42, POT, -2.55, 0.21, -2.45);
  for (let i = 0; i < 12; i++) {
    const a = i / 12 * Math.PI * 2, l = put(new THREE.Mesh(new THREE.SphereGeometry(0.2, 10, 8), LEAF[i % 3]), -2.55 + Math.cos(a) * 0.14, 0.75 + (i % 4) * 0.1, -2.45 + Math.sin(a) * 0.14);
    l.scale.set(0.45, 1.5, 0.3); l.rotation.set(Math.sin(a) * 0.55, 0, -Math.cos(a) * 0.55);
  }
  box(0.36, 0.05, 1.7, mat('#a8734f'), -2.82, 2.25, -0.6);
  ['#d9a441', '#3d7a7a', '#c46b78', '#59609a', '#e6cfa8', '#7aa66f', '#c46b78', '#d9a441'].forEach((c, i) => {
    const h = 0.32 + (i * 37 % 11) / 60, b = box(0.26, h, 0.09, mat(c), -2.82, 2.275 + h / 2, -1.25 + i * 0.11);
    if (i === 7) { b.rotation.x = 0.35; b.position.z += 0.06; }
  });
  put(new THREE.Mesh(new THREE.SphereGeometry(0.12, 14, 10), mat('#7aa66f')), -2.82, 2.4, -0.1);
  const poster = put(new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.65), new THREE.MeshStandardMaterial({map: canvas(180, 130, (g, w, h) => {
    g.fillStyle = '#f0e3c8'; g.fillRect(0, 0, w, h); g.fillStyle = '#e07a5f'; g.beginPath(); g.arc(w * 0.62, h * 0.42, 26, 0, 7); g.fill();
    g.fillStyle = '#3d7a7a'; g.beginPath(); g.moveTo(0, h); g.lineTo(w * 0.35, h * 0.45); g.lineTo(w * 0.7, h); g.fill();
    g.fillStyle = '#59609a'; g.beginPath(); g.moveTo(w * 0.4, h); g.lineTo(w * 0.75, h * 0.55); g.lineTo(w, h * 0.8); g.lineTo(w, h); g.fill();
  }), roughness: 0.9})), -2.99, 1.65, -0.6);
  poster.rotation.y = Math.PI / 2;
  [[0.6, 1.4, '#d9a441', 0], [0.7, 1.35, '#59609a', 0.1], [0.62, 1.42, '#3d7a7a', -0.08]].forEach((b, i) => {
    const m = rbox(b[0], 0.09, 0.45, 0.015, mat(b[2]), -2.3 + 0.03 * i, 0.045 + i * 0.09, 0.9 + 0.02 * i); m.rotation.y = b[3];
  });
  [[0.9, 0.7, 0.4], [1.5, -0.5, -0.6], [-1.4, 1.6, 1.1]].forEach(p => {
    const m = put(new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.42), mat('#f4efe4')), p[0], 0.04, p[1]); m.rotation.set(-Math.PI / 2, 0, p[2]);
  });
  put(new THREE.Mesh(new THREE.IcosahedronGeometry(0.08, 0), mat('#f4efe4')), 1.9, 0.08, -1.1);
  const beanbag = put(new THREE.Mesh(new THREE.SphereGeometry(0.5, 20, 14), mat('#6b6aa8')), -2.1, 0.3, 1.6); beanbag.scale.set(1, 0.6, 1);
  // the cool light of the night outside, and a soft room fill
  const hemi = new THREE.HemisphereLight('#8691d0', '#4a3546', 1.5); scene.add(hemi);
  const fairy = new THREE.PointLight('#ffc98a', 2.2, 5, 1.6); fairy.position.set(0.9, 3.0, -2.4); scene.add(fairy);
  const room = new THREE.PointLight('#ffb27a', 3, 8, 1.5); room.position.set(0.6, 2.7, 0.6); scene.add(room);
  const moonLight = new THREE.DirectionalLight('#8fa6ff', 0.9); moonLight.position.set(-2, 6, -8); scene.add(moonLight);

  // ---- the town around the room, for the last step. The room is the corner flat on the first floor of a small building, its window over a
  // street and a park, its open sides over a crossroads; around it a grid of blocks that goes on into the haze. It is shown only once the
  // camera pulls back past every close framing or turns to the outside (`wide`), so the steps look as they always did. Cheap: unlit materials,
  // one instanced box for every building (the windows painted once on a canvas and placed by world position in the shader), a few more
  // instanced meshes for pavements, lamps, trees and car lights; nothing in it casts a shadow.
  const town = new THREE.Group(); town.visible = false; scene.add(town);
  let ts = 11;
  function trnd() { ts = (ts * 16807) % 2147483647; return (ts - 1) / 2147483646; }   // its own sequence: the room's stays as it was
  const FH = TOP, STREET = -FH, HAZE = new THREE.Color('#2c2a57');   // a storey is as tall as the room, the street one storey down
  const windowTex = canvas(512, 512, (g, w, h) => {   // 8 windows across 16 units, four storeys
    const u = w / 16, v = h / (4 * FH);
    g.fillStyle = '#4a4378'; g.fillRect(0, 0, w, h);
    for (let f = 0; f < 4; f++) {
      const floor = h - f * FH * v;
      g.fillStyle = 'rgba(20,16,40,.35)'; g.fillRect(0, floor - 0.14 * v, w, 0.14 * v);
      for (let c = 0; c < 8; c++) {
        const r = trnd(), x = (c * 2 + 0.45) * u, y = floor - 2.8 * v;
        g.fillStyle = r < 0.22 ? '#ffcf86' : r < 0.28 ? '#ffe2a8' : r < 0.32 ? '#9fd8ff' : r < 0.37 ? '#ffb870' : '#1c1d3e';
        g.fillRect(x, y, 1.1 * u, 1.6 * v);
        if (r < 0.37) { g.fillStyle = 'rgba(60,40,70,.45)'; g.fillRect(x + 0.53 * u, y, 0.05 * u, 1.6 * v); g.fillRect(x, y + 0.55 * v, 1.1 * u, 0.05 * v); }
      }
    }
  });
  windowTex.wrapS = windowTex.wrapT = THREE.RepeatWrapping;
  const fogged = {fog: true, toneMapped: false};
  const BLDG = new THREE.MeshBasicMaterial(Object.assign({map: windowTex}, fogged));
  BLDG.onBeforeCompile = sh => {   // windows by where a face is in the world (whole storeys, every size of box), shifted per building; none on roofs
    sh.vertexShader = sh.vertexShader.replace('#include <uv_vertex>', `#include <uv_vertex>
      vec3 townP = (modelMatrix * instanceMatrix * vec4(position, 1.0)).xyz, townN = abs(normal);
      float townId = float(gl_InstanceID);
      vTownRoof = townN.y > 0.5 ? 1.0 : 0.0;
      vMapUv = townN.y > 0.5 ? vec2(0.01, 0.1) : vec2((townN.x > 0.5 ? townP.z : townP.x) / 16.0 + floor(fract(townId * 0.618) * 8.0) / 8.0,
        (townP.y + ${FH.toFixed(2)}) / ${(4 * FH).toFixed(2)} + floor(fract(townId * 0.371) * 4.0) / 4.0);`)
      .replace('void main() {', 'varying float vTownRoof;\nvoid main() {');
    sh.fragmentShader = sh.fragmentShader.replace('#include <color_fragment>', `
      float townLit = smoothstep(0.42, 0.6, max(sampledDiffuseColor.r, sampledDiffuseColor.b)) * (1.0 - vTownRoof);
      diffuseColor.rgb = mix(diffuseColor.rgb * vColor, diffuseColor.rgb, townLit) * mix(1.0, 0.7, vTownRoof);`)
      .replace('void main() {', 'varying float vTownRoof;\nvoid main() {');
  };
  // the grid: blocks of 10 x 6.3 between streets 4 wide. The room's block is (0, 0), x -7..3 and z -3.3..3: the room is its corner over a
  // shop, the rest of the building beside it; behind the window, over the street, the park (0, -1); in front of the open sides a crossroads
  const lots = [], blocks = [];
  function lot(x0, x1, z0, z1, bottom, top, home) { lots.push([x0, x1, z0, z1, bottom, top, home]); }
  for (let j = -5; j <= 5; j++) for (let k = -6; k <= 6; k++) {
    const x0 = -7 + j * 14, x1 = x0 + 10, z0 = -3.3 + k * 10.3, z1 = z0 + 6.3, far = Math.hypot((x0 + x1) / 2, (z0 + z1) / 2);
    if (far > 62) continue;
    const park = j === 0 && k === -1;
    blocks.push([x0, x1, z0, z1, park]);
    if (park) continue;
    if (j === 0 && k === 0) {
      lot(-3.28, 2.98, -3.28, 2.98, STREET - 0.05, -0.2, true);   // the shop under the room (its top is inside the room's floor)
      lot(-7, -3.1, -3.32, 3.05, STREET - 0.05, TOP - 0.05, true);   // the rest of the building: it takes in the room's left wall, its top just under the wall's
      continue;
    }
    // low on the two sides the camera looks from: between the room and the diorama's camera, and past the park, where it goes out
    const front = (j >= 0 && k >= 0) || (j >= 1 && k >= -1) || (k <= -2 && j >= -1 && j <= 2);
    let x = x0;
    while (x < x1 - 0.01) {
      const w = Math.min(x1 - x, 2.6 + trnd() * 3.2), split = trnd() < 0.5;
      for (let s = 0; s < (split ? 2 : 1); s++) {
        // low houses round the room, taller further out, and towers in the distance: the skyline over the roofs
        let storeys = 1 + Math.floor(trnd() * (far < 20 ? 3 : 4)) + (far > 36 && trnd() < 0.45 ? 3 + Math.floor(trnd() * 5) : 0);
        if (front) storeys = Math.min(storeys, far < 22 ? 1 : far < 40 ? 2 : 3);
        const back = trnd() * 0.4, za = split ? (s ? (z0 + z1) / 2 : z0 + back) : z0 + back, zb = split ? (s ? z1 - back : (z0 + z1) / 2) : z1 - back;
        lot(x, x + w, za, zb, STREET - 0.05, STREET + storeys * FH);
      }
      x += w;
    }
  }
  const houses = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), BLDG, lots.length), tint = new THREE.Color(), white = new THREE.Color(1, 1, 1);
  const TINTS = ['#9b8fd6', '#8a9fd0', '#c39ac0', '#86b5c2', '#b7a3e0', '#d0a7a0'];
  const HOME = '#d8a49c';   // the room's own building
  lots.forEach((l, n) => {
    dummy.position.set((l[0] + l[1]) / 2, (l[4] + l[5]) / 2, (l[2] + l[3]) / 2); dummy.rotation.set(0, 0, 0);
    dummy.scale.set(l[1] - l[0], l[5] - l[4], l[3] - l[2]); dummy.updateMatrix(); houses.setMatrixAt(n, dummy.matrix);
    houses.setColorAt(n, l[6] ? tint.set(HOME) : tint.set(TINTS[Math.floor(trnd() * TINTS.length)]).lerp(white, 0.1 + trnd() * 0.25));
  });
  town.add(houses);
  // the room from outside: the building's face around its window, a steep slate roof, and the room's two missing walls. Each of these faces
  // only the outside: from anywhere the steps look from they are seen from behind, and a face seen from behind is not drawn
  const FACADE_COLOR = new THREE.Color('#4a4378').multiply(new THREE.Color(HOME));   // the painted walls' colour in the building's tint, without windows
  const FACADE = new THREE.MeshBasicMaterial(Object.assign({color: FACADE_COLOR.clone()}, fogged)), SLATE = new THREE.MeshBasicMaterial(Object.assign({color: '#34305a'}, fogged));
  const fz = -3.325, fd = 0.04;   // in front of the back wall (z -3.25) and the floor's edge (z -3.3): no face of it lies in theirs
  const faces = [[-3.1, WX0, -0.2, 3.8, fz, fd], [WX1, 3.0, -0.2, 3.8, fz, fd], [WX0, WX1, -0.2, WY0, fz, fd], [WX0, WX1, WY1, 3.8, fz, fd],
    [-7.05, 3.05, 3.545, 3.695, -3.38, 0.16]];   // and the eave, low enough to stay hidden behind the wall's top from inside
  const facade = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), FACADE, faces.length);
  faces.forEach((p, n) => {
    dummy.position.set((p[0] + p[1]) / 2, (p[2] + p[3]) / 2, p[4]); dummy.rotation.set(0, 0, 0); dummy.scale.set(p[1] - p[0], p[3] - p[2], p[5]); dummy.updateMatrix();
    facade.setMatrixAt(n, dummy.matrix);
  });
  town.add(facade);
  const roofAt = new THREE.Vector3(-2, (3.7 + 5.2) / 2, (-3.38 - 2.66) / 2), roofN = new THREE.Vector3(0, 0.72, -1.5).normalize();
  const roof = new THREE.Mesh(new THREE.PlaneGeometry(10, Math.hypot(1.5, 0.72)), SLATE); roof.position.copy(roofAt); roof.lookAt(roofAt.clone().add(roofN)); town.add(roof);
  const inner = [[0, 1.95, 2.99, 6.0, Math.PI], [2.99, 1.95, 0, 6.0, -Math.PI / 2]];   // the front wall and the right one, from inside
  inner.forEach(p => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(p[3], TOP), WALL); m.position.set(p[0], p[1], p[2]); m.rotation.y = p[4]; m.receiveShadow = true; town.add(m);
  });
  // the ground: asphalt, a pavement or a lawn on every block
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(130, 130), new THREE.MeshBasicMaterial(Object.assign({color: '#1e1d38'}, fogged)));
  ground.rotation.x = -Math.PI / 2; ground.position.set(0, STREET, 0); town.add(ground);
  const pave = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 0.1, 1), new THREE.MeshBasicMaterial(Object.assign({color: '#ffffff'}, fogged)), blocks.length);
  blocks.forEach((b, n) => {
    dummy.position.set((b[0] + b[1]) / 2, STREET + 0.05, (b[2] + b[3]) / 2); dummy.rotation.set(0, 0, 0); dummy.scale.set(b[1] - b[0] + 0.8, 1, b[3] - b[2] + 0.8);
    dummy.updateMatrix(); pave.setMatrixAt(n, dummy.matrix); pave.setColorAt(n, tint.set(b[4] ? '#2f4a4a' : '#3a3658'));
  });
  town.add(pave);
  // street lamps, each with a warm pool on the road; the park has its own along its path
  const lampsAt = [];
  for (let j = -3; j <= 3; j++) for (let k = -3; k <= 3; k++) {
    const cx = -7 + j * 14, cz = -3.3 + k * 10.3;   // each block's corner on the far side of its streets
    lampsAt.push([cx - 0.15, cz + 3.1], [cx + 5, cz - 0.15]);
  }
  [[-5.5, -10.4], [-1, -10.4], [2.6, -10.4]].forEach(p => lampsAt.push(p));
  const poles = new THREE.InstancedMesh(new THREE.BoxGeometry(0.08, 2.6, 0.08), new THREE.MeshBasicMaterial(Object.assign({color: '#17162e'}, fogged)), lampsAt.length);
  const heads = new THREE.InstancedMesh(new THREE.SphereGeometry(0.16, 8, 6), new THREE.MeshBasicMaterial(Object.assign({color: '#ffdcaa'}, fogged)), lampsAt.length);
  const poolTex = canvas(64, 64, (g, w) => { const r = g.createRadialGradient(32, 32, 1, 32, 32, 32); r.addColorStop(0, 'rgba(255,196,128,.55)'); r.addColorStop(1, 'rgba(255,196,128,0)'); g.fillStyle = r; g.fillRect(0, 0, w, w); });
  const pools = new THREE.InstancedMesh(new THREE.PlaneGeometry(3.6, 3.6), new THREE.MeshBasicMaterial({map: poolTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false}), lampsAt.length);
  lampsAt.forEach((p, n) => {
    dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1);
    dummy.position.set(p[0], STREET + 1.4, p[1]); dummy.updateMatrix(); poles.setMatrixAt(n, dummy.matrix);
    dummy.position.set(p[0], STREET + 2.75, p[1]); dummy.updateMatrix(); heads.setMatrixAt(n, dummy.matrix);
    dummy.position.set(p[0], STREET + 0.13, p[1]); dummy.rotation.set(-Math.PI / 2, 0, 0); dummy.updateMatrix(); pools.setMatrixAt(n, dummy.matrix);
  });
  town.add(poles, heads, pools);
  // trees: the park, and a few along the pavements
  const treesAt = [];
  for (let i = 0; i < 16; i++) treesAt.push([-6.4 + trnd() * 9, -13 + trnd() * 4.8, 0.5 + trnd() * 0.3]);
  for (let i = 0; i < 30; i++) { const b = blocks[Math.floor(trnd() * blocks.length)]; if (!b[4]) treesAt.push([b[0] + trnd() * (b[1] - b[0]), b[2] - 0.25, 0.38 + trnd() * 0.18]); }
  const trees = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 0), new THREE.MeshLambertMaterial({color: '#ffffff', fog: true}), treesAt.length);
  treesAt.forEach((p, n) => {
    dummy.position.set(p[0], STREET + 0.6 + p[2] * 1.2, p[1]); dummy.rotation.set(trnd(), trnd(), 0); dummy.scale.set(p[2], p[2] * 1.25, p[2]); dummy.updateMatrix();
    trees.setMatrixAt(n, dummy.matrix); trees.setColorAt(n, tint.setHSL(0.36 + trnd() * 0.1, 0.32, 0.3 + trnd() * 0.12));
  });
  town.add(trees);
  // car lights, slowly along the streets round the room's block: white ahead, red behind
  const CARS = 10, carLights = new THREE.InstancedMesh(new THREE.BoxGeometry(0.16, 0.12, 0.16), new THREE.MeshBasicMaterial({color: '#ffffff', fog: true, toneMapped: false}), CARS * 4);
  const cars = [];
  for (let i = 0; i < CARS; i++) {
    const c = {along: i % 3 ? 'x' : 'z', at: trnd() * 80, speed: 0.9 + trnd() * 0.7, back: i % 2 === 0, road: [5.0, -5.3, -9.0][i % 3] + (i % 2 ? 0.8 : -0.8)};
    if (c.along === 'z') c.road = [5.0, -9.0][i % 2] + (i % 2 ? 0.8 : -0.8);
    cars.push(c);
    [0, 1, 2, 3].forEach(q => carLights.setColorAt(4 * i + q, tint.set(q < 2 ? '#fff3d6' : '#ff3d3d')));
  }
  town.add(carLights);
  function driveCars(t) {
    cars.forEach((c, i) => {
      const s = ((c.at + t * c.speed) % 80) - 40, run = c.back ? -s : s, ahead = c.back ? -1 : 1;
      [[0.9, -0.28], [0.9, 0.28], [-0.9, -0.28], [-0.9, 0.28]].forEach((q, k) => {
        const a = run + q[0] * ahead;
        if (c.along === 'x') dummy.position.set(a, STREET + 0.42, c.road + q[1]); else dummy.position.set(c.road + q[1], STREET + 0.42, a);
        dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1); dummy.updateMatrix(); carLights.setMatrixAt(4 * i + k, dummy.matrix);
      });
    });
    carLights.instanceMatrix.needsUpdate = true;
  }
  // the sky: a quad that goes with the camera, behind everything: the haze low down (where the town fades into it), stars and the moon above
  const skyMat = new THREE.MeshBasicMaterial({map: canvas(1024, 466, (g, w, h) => {
    const s = g.createLinearGradient(0, 0, 0, h);
    s.addColorStop(0, '#0b0d2a'); s.addColorStop(0.35, '#16184a'); s.addColorStop(0.62, '#2c2a57'); s.addColorStop(1, '#2c2a57');
    g.fillStyle = s; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 220; i++) { const y = trnd() * h * 0.6; g.fillStyle = 'rgba(255,245,225,' + (0.25 + trnd() * 0.6) * (1 - y / (h * 0.65)) + ')'; g.beginPath(); g.arc(trnd() * w, y, trnd() < 0.15 ? 1.6 : 1, 0, 7); g.fill(); }
    const mx = w * 0.8, my = h * 0.16, r = g.createRadialGradient(mx, my, 4, mx, my, 70); r.addColorStop(0, 'rgba(255,240,205,.4)'); r.addColorStop(1, 'rgba(255,240,205,0)');
    g.fillStyle = r; g.fillRect(mx - 70, my - 70, 140, 140); g.fillStyle = '#fff2d2'; g.beginPath(); g.arc(mx, my, 15, 0, 7); g.fill();
    g.fillStyle = 'rgba(214,196,170,.5)'; g.beginPath(); g.arc(mx - 5, my - 3, 3.5, 0, 7); g.arc(mx + 5, my + 5, 2.6, 0, 7); g.fill();
  }), depthWrite: false, fog: false, toneMapped: false});
  const sky = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), skyMat); sky.renderOrder = -1; camera.add(sky); scene.add(camera);   // its canvas is about as wide as the stage: a round moon
  scene.fog = new THREE.Fog(HAZE.clone(), 200, 300);
  // the screen's light through the window at night: a cool sheen on the glass and a soft glow on the wall round it, both with the screen's flicker
  const glass = new THREE.Mesh(new THREE.PlaneGeometry(WX1 - WX0, WY1 - WY0), new THREE.MeshBasicMaterial({color: '#8fb8ff', transparent: true, opacity: 0, depthWrite: false,
    blending: THREE.AdditiveBlending, toneMapped: false}));
  glass.position.set((WX0 + WX1) / 2, (WY0 + WY1) / 2, WZ - 0.12); glass.rotation.y = Math.PI; town.add(glass);
  const halo = new THREE.Mesh(new THREE.PlaneGeometry(7.5, 4.6), new THREE.MeshBasicMaterial({map: canvas(128, 128, (g, w) => {
    const r = g.createRadialGradient(w / 2, w / 2, 4, w / 2, w / 2, w / 2); r.addColorStop(0, 'rgba(150,190,255,.7)'); r.addColorStop(0.4, 'rgba(150,190,255,.28)'); r.addColorStop(1, 'rgba(150,190,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, w, w);
  }), transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false}));
  halo.position.set((WX0 + WX1) / 2, (WY0 + WY1) / 2 - 0.2, fz - fd); halo.rotation.y = Math.PI; town.add(halo);
  const glowTex = canvas(128, 128, (g, w) => {
    const r = g.createRadialGradient(w / 2, w / 2, 2, w / 2, w / 2, w / 2); r.addColorStop(0, 'rgba(150,190,255,.8)'); r.addColorStop(0.3, 'rgba(140,180,255,.4)'); r.addColorStop(1, 'rgba(150,190,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, w, w);
  });
  const screenGlow = new THREE.Sprite(new THREE.SpriteMaterial({map: glowTex, color: '#ffffff', transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false}));
  pc.updateMatrixWorld(); screenGlow.position.copy(pc.localToWorld(new THREE.Vector3(0, 0.72, 0.75))); screenGlow.scale.setScalar(3.2); town.add(screenGlow);   // round the monitor, seen from behind it
  town.traverse(o => { o.castShadow = false; });
  let wide = 0, night = 0;   // wide: the town is shown (0 inside the close framings); night: the camera is outside, and the room's lights are low
  const smooth = (a, b, v) => { const k = Math.min(Math.max((v - a) / (b - a), 0), 1); return k * k * (3 - 2 * k); };
  const HOUSES = new THREE.Color(1, 1, 1), townMats = [[poles, '#17162e'], [heads, '#ffdcaa'], [ground, '#1e1d38'], [pave, '#ffffff'], [trees, '#ffffff'], [carLights, '#ffffff'],
    [{material: FACADE}, FACADE_COLOR], [{material: SLATE}, '#34305a']];
  function outsideLook(f) {
    wide = Math.max(smooth(3.5, 6, f.h), smooth(58, 95, f.az)); night = smooth(75, 185, f.az);
    town.visible = sky.visible = wide > 0;
    outside.forEach(m => { m.visible = wide < 1; if (m !== stars) m.material.opacity = 1 - wide; });   // the painted view through the window gives way to the town
    BLDG.color.copy(HOUSES).multiplyScalar(wide); townMats.forEach(s => s[0].material.color.set(s[1]).multiplyScalar(wide));
    pools.material.opacity = wide; skyMat.color.setScalar(wide); scene.fog.color.copy(HAZE).multiplyScalar(wide);
    scene.fog.near = f.d + f.fn; scene.fog.far = f.d + f.ff;
  }

  // ---- the screen: one drawing per step and state
  const ink = '#' + ACCENT.getHexString();
  function poly(points, x, y, s, rot, fill) {
    sg.save(); sg.translate(x, y); sg.rotate(rot || 0); sg.fillStyle = fill; sg.beginPath();
    points.forEach((p, i) => i ? sg.lineTo(p[0] * s, p[1] * s) : sg.moveTo(p[0] * s, p[1] * s)); sg.closePath(); sg.fill(); sg.restore();
  }
  function rr(x, y, w, h, r, fill) { sg.fillStyle = fill; sg.beginPath(); sg.roundRect(x, y, w, h, r); sg.fill(); }
  function win(x, y, w, h, bar) {
    rr(x + 4, y + 6, w, h, 12, 'rgba(0,0,0,.25)'); rr(x, y, w, h, 12, '#f7f2e6'); sg.save(); sg.beginPath(); sg.roundRect(x, y, w, h, 12); sg.clip();
    sg.fillStyle = bar; sg.fillRect(x, y, w, 26); sg.restore();
    ['#ff7a6b', '#ffc35a', '#5fd07a'].forEach((c, i) => { sg.fillStyle = c; sg.beginPath(); sg.arc(x + 16 + i * 16, y + 13, 5, 0, 7); sg.fill(); });
  }
  function lines(x, y, w, n, fill) { for (let i = 0; i < n; i++) rr(x, y + i * 22, w * (i % 3 === 2 ? 0.6 : 1), 9, 4.5, fill); }
  function wave(cx, cy, amp, t, n) {
    for (let i = 0; i < n; i++) {
      const k = Math.abs(i - (n - 1) / 2) / n, h = 20 + amp * (0.35 + 0.65 * Math.abs(Math.sin(t * 5 + i * 0.9))) * (1 - k * 1.4);
      rr(cx - n * 17 + i * 34 + 7, cy - h / 2, 20, h, 10, ink);
    }
  }
  function check(cx, cy, k) {
    if (k <= 0) return;
    const s = 1 + 0.18 * Math.sin(Math.min(k, 1) * Math.PI);
    sg.save(); sg.translate(cx, cy); sg.scale(s * Math.min(k * 2, 1), s * Math.min(k * 2, 1));
    sg.fillStyle = '#3fbf6a'; sg.beginPath(); sg.arc(0, 0, 46, 0, 7); sg.fill();
    sg.strokeStyle = '#fff'; sg.lineWidth = 11; sg.lineCap = sg.lineJoin = 'round'; sg.beginPath(); sg.moveTo(-20, 2); sg.lineTo(-6, 16); sg.lineTo(22, -14); sg.stroke();
    sg.restore();
  }
  function drawScreen(t) {
    const s = state, step = s.step, talk = s.talk, waiting = s.status_kind === 'wait';
    const bg = sg.createLinearGradient(0, 0, 0, SH); bg.addColorStop(0, '#22305a'); bg.addColorStop(1, '#3a2f5e');
    sg.fillStyle = bg; sg.fillRect(0, 0, SW, SH);
    sg.fillStyle = 'rgba(255,255,255,.035)'; for (let y = 0; y < SH; y += 4) sg.fillRect(0, y, SW, 1);
    const bob = Math.sin(t * 1.6) * 6, cx = SW / 2, cy = SH / 2;
    const dot = (x, y, sc, fill) => poly(opts.dotShape, x, y, sc || 7, t * 0.4, fill || ink);
    const ptr = (x, y, sc) => { poly(opts.pointerShape, x + 3, y + 4, sc || 4.2, 0, 'rgba(0,0,0,.35)'); poly(opts.pointerShape, x, y, sc || 4.2, 0, ink); };
    if (step === 'welcome' || step === 'done') {
      const g = sg.createRadialGradient(cx, cy + bob, 4, cx, cy + bob, 170); g.addColorStop(0, 'rgba(160,200,255,.35)'); g.addColorStop(1, 'rgba(160,200,255,0)');
      sg.fillStyle = g; sg.fillRect(0, 0, SW, SH); dot(cx, cy + bob, 14);
    } else if (step === 'think') {
      for (let i = 0; i < 5; i++) for (let j = 0; j < 9; j++) {
        const on = (Math.sin(t * 2 + i * 1.3 + j * 0.7) + 1) / 2;
        sg.fillStyle = 'rgba(170,200,255,' + (0.15 + on * 0.7) + ')'; sg.beginPath(); sg.arc(cx - 160 + j * 40, 90 + i * 34, 5 + on * 4, 0, 7); sg.fill();
      }
      rr(cx - 150, 290, 300, 16, 8, 'rgba(255,255,255,.15)'); rr(cx - 150, 290, 300 * ((t * 0.12) % 1), 16, 8, ink);
    } else if (step === 'microphone') {
      sg.fillStyle = 'rgba(255,255,255,.1)'; sg.beginPath(); sg.arc(cx, cy, 150, 0, 7); sg.fill();
      wave(cx, cy, waiting ? 190 : 70, t, 9);
    } else if (step === 'accessibility') {
      win(70, 60, 372, 260, '#e4dccb'); lines(100, 110, 200, 3, '#d8cfbd');
      const k = (t % 3.2) / 3.2, press = s.step_done ? 1 : (k > 0.55 && k < 0.7 ? 1 : 0);
      const bx = 280, by = 230, bw = 130, bh = 52;
      rr(bx, by + (press ? 3 : 0), bw, bh, 14, s.step_done ? '#3fbf6a' : ink);
      rr(bx + 34, by + 22 + (press ? 3 : 0), bw - 68, 9, 4.5, 'rgba(255,255,255,.85)');
      if (press && !s.step_done) { sg.strokeStyle = 'rgba(255,255,255,.7)'; sg.lineWidth = 4; sg.beginPath(); sg.arc(bx + bw / 2, by + bh / 2, 30 + (k - 0.55) * 300, 0, 7); sg.stroke(); }
      const e = Math.min(k / 0.5, 1), ease = e * e * (3 - 2 * e), px = 150 + (bx + bw / 2 + 10 - 150) * ease, py = 140 + (by + bh / 2 + 8 - 140) * ease;
      ptr(s.step_done ? bx + bw / 2 + 10 : px, s.step_done ? by + bh / 2 + 8 : py);
    } else if (step === 'input') {
      const down = keyDown(t);
      rr(cx - 70, cy - 64 + down * 6, 140, 128, 26, 'rgba(0,0,0,.25)');
      rr(cx - 70, cy - 70 + down * 6, 140, 128, 26, down ? ink : '#f6efe0');
      sg.fillStyle = down ? '#fff' : '#3a3a48'; sg.font = '600 72px -apple-system,Helvetica,sans-serif'; sg.textAlign = 'center'; sg.textBaseline = 'middle';
      sg.fillText(s.key[0] || '⌥', cx, cy - 8 + down * 6);
    } else if (step === 'screen') {
      win(60, 50, 230, 170, '#e4dccb'); lines(80, 96, 150, 4, '#d8cfbd'); win(250, 140, 200, 150, '#cfe3e0'); lines(270, 186, 120, 3, '#c9d9d6');
      const y = 40 + ((t * 0.45) % 1) * 290, f = 30, c = s.step_done ? '#3fbf6a' : ink;
      sg.fillStyle = c; sg.globalAlpha = 0.22; sg.fillRect(30, y - 18, SW - 60, 36); sg.globalAlpha = 1; sg.fillRect(30, y - 1.5, SW - 60, 3);
      sg.strokeStyle = c; sg.lineWidth = 7; sg.lineCap = 'round';
      [[24, 24, 1, 1], [SW - 24, 24, -1, 1], [24, SH - 24, 1, -1], [SW - 24, SH - 24, -1, -1]].forEach(b => {
        sg.beginPath(); sg.moveTo(b[0], b[1] + f * b[3]); sg.lineTo(b[0], b[1]); sg.lineTo(b[0] + f * b[2], b[1]); sg.stroke();
      });
    } else if (step === 'try') {
      const open = s.step_done ? 1 : notes;
      if (open > 0.01) {
        const w = 360 * (0.5 + open * 0.5), h = 270 * (0.5 + open * 0.5);
        sg.globalAlpha = Math.min(open * 1.5, 1); win(cx - w / 2, cy - h / 2, w, h, '#ffd76a');
        if (open > 0.9) { lines(cx - w / 2 + 26, cy - h / 2 + 50, w - 80, 3, '#e6dcc6'); if (Math.floor(t * 2) % 2) rr(cx - w / 2 + 26, cy - h / 2 + 116, 4, 22, 2, '#3a3a48'); }
        sg.globalAlpha = 1;
      }
      if (open < 0.3) {
        if (talk === 'listening') wave(cx, cy + 120 * open, 180, t, 7);
        else if (talk === 'thinking' || talk === 'loading') for (let i = 0; i < 3; i++) dot(cx - 80 + i * 80, cy + Math.sin(t * 5 - i) * 18, 9);
        else dot(cx, cy + bob, 12);
      }
    }
    if (s.step_done) check(SW - 70, 70, Math.min((t - beat) * 2.2, 1));
    screenTex.needsUpdate = true;
  }

  // ---- framings: where the camera is for each step (d: how far back it stands; fn, ff: where the haze starts and ends, past what it looks at)
  function dir(az, el) { az *= Math.PI / 180; el *= Math.PI / 180; return new THREE.Vector3(-Math.sin(az) * Math.cos(el), -Math.sin(el), -Math.cos(az) * Math.cos(el)); }
  const CLOSE = {d: 30, fn: 200, ff: 300};
  const FRAMES = {
    welcome: {az: 45, el: 32, x: -0.15, y: 1.85, z: -2.2, h: 3.4},
    think: {az: 38, el: 30, x: -0.2, y: 1.72, z: -2.1, h: 2.2},
    microphone: {az: 30, el: 26, x: -0.17, y: 1.72, z: -2.05, h: 1.75},
    accessibility: {az: 53, el: 30, x: 0.08, y: 1.6, z: -1.95, h: 1.95},
    input: {az: 40, el: 46, x: -0.2, y: 1.24, z: -1.82, h: 1.35},
    screen: {az: 36, el: 24, x: -0.18, y: 1.72, z: -2.05, h: 1.5},
    try: {az: 44, el: 36, x: -0.1, y: 1.52, z: -1.95, h: 2.1},
    // the last step in two beats: the camera pulls back until the room is a little diorama in its town, then, slowly, goes out and looks
    // back at its window from over the park, the room's lights low and the computer's glow the light in it
    done: {az: 45, el: 28, x: 0.3, y: 0.6, z: 0.3, h: 14, d: 40, fn: 2, ff: 34, ms: 2400, hold: 2600, then: 'outside'},
    outside: {az: 201, el: -2, x: -0.35, y: 3.75, z: -3.3, h: 6.4, d: 12, fn: 14, ff: 85, ms: 6500, arc: 12}   // arc: up over the roofs on the way
  };
  for (const k in FRAMES) FRAMES[k] = Object.assign({}, CLOSE, FRAMES[k]);
  const MOVES = ['az', 'el', 'x', 'y', 'z', 'h', 'd', 'fn', 'ff'];
  let from = null, to = FRAMES.welcome, aim = to, cur = Object.assign({}, to), flight = 1, state = {step: 'welcome', key: ['⌥', 'Left Option'], talk: 'ready'};
  let flightStart = null, holdStart = null, beat = -10, notes = 0, last = 0, clock = 0, running = false, dirty = true, held = false;
  function keyDown(t) { return held ? 1 : (state.step === 'input' ? ((t % 2.4) / 2.4 > 0.45 && (t % 2.4) / 2.4 < 0.68 ? 1 : 0) : 0); }
  function fly(next) { from = Object.assign({}, cur); to = next; flight = 0; flightStart = null; holdStart = null; }
  const target = new THREE.Vector3();
  function place(t) {
    const sway = still.matches ? 0 : Math.sin(t * 0.21) * 1.6, lift = still.matches ? 0 : Math.sin(t * 0.33) * 0.03;
    target.set(cur.x, cur.y + lift, cur.z);
    camera.position.copy(target).addScaledVector(dir(cur.az + sway, cur.el), -cur.d);
    camera.lookAt(target);
    const w = stage.clientWidth || 520, h = stage.clientHeight || 236, a = w / h;
    camera.left = -cur.h * a / 2; camera.right = cur.h * a / 2; camera.top = cur.h / 2; camera.bottom = -cur.h / 2;
    camera.far = cur.d + 90; camera.updateProjectionMatrix();
    camera.updateMatrixWorld(); updateClip();
    sky.position.z = -(cur.d + 89); sky.scale.set((camera.right - camera.left) * 1.02, (camera.top - camera.bottom) * 1.02, 1);
  }
  function size() { renderer.setSize(stage.clientWidth || 520, stage.clientHeight || 236, false); dirty = true; wake(); }
  // the computer's glow outside at night: a calm, irregular flicker of a few percent, slow waves and now and then a soft dip, never a jump
  function flicker(t) {
    const waves = 0.5 * Math.sin(t * 2.3) + 0.3 * Math.sin(t * 5.9 + 1.3) + 0.2 * Math.sin(t * 11.7 + 0.4);
    const dip = Math.max(0, Math.sin(t * 0.61) * Math.sin(t * 1.13 + 0.8) - 0.55) / 0.45;
    return 0.06 * waves - 0.14 * dip * dip;
  }
  function frame(now) {
    running = false;
    if (document.hidden || !stage.offsetParent) { last = 0; return; }   // hidden (or the stage is, on the think step): nothing is drawn
    const dt = Math.min((now - (last || now)) / 1000, 0.1), idle = !still.matches;
    if (flight < 1) {
      if (flightStart === null) flightStart = now;
      flight = still.matches ? 1 : Math.min((now - flightStart) / (to.ms || 1050), 1);   // by the clock, so a slow frame does not slow the flight
      const e = flight < 0.5 ? 4 * flight ** 3 : 1 - (-2 * flight + 2) ** 3 / 2;
      MOVES.forEach(k => { cur[k] = from[k] + (to[k] - from[k]) * (to.arc && (k === 'el' || k === 'd') ? e * e * e : e); });
      if (to.arc) cur.el += to.arc * Math.sin(Math.PI * e);   // it comes down to the street only at the end, over the park
      dirty = true;
    } else if (to.then && idle) {   // a framing with a second beat: held a moment, then on to the next
      if (holdStart === null) holdStart = now;
      if (now - holdStart > to.hold) fly(FRAMES[to.then]);
    }
    const moving = flight < 1 || idle;
    if (idle && flight >= 1 && now - last < 1000 / 30 - 2 && !dirty) { schedule(); return; }   // idle: about 30 frames a second is plenty
    clock += idle ? dt : 0; last = now;
    const t = clock;
    const wantNotes = state.step === 'try' && (state.step_done || state.talk === 'thinking') ? 1 : 0;
    notes = still.matches ? wantNotes : notes + (wantNotes - notes) * Math.min(dt * 2.2, 1);
    const down = keyDown(t);
    for (const name in special) {
      const m = special[name], lit = name === keyName() ? down : 0;
      m.position.y = 0.08 - lit * 0.022; m.material.emissiveIntensity = name === keyName() ? 0.3 + lit * 1.4 : 0;
      m.material.color.set(name === keyName() ? (lit ? ACCENT : TALK) : '#f6efe0');
      if (name === keyName()) { m.getWorldPosition(keyGlow.position); keyGlow.position.y += 0.03; keyGlow.material.opacity = lit * 0.9; }
    }
    mouse.position.y = DY + 0.04 - (state.step === 'accessibility' && (t % 3.2) / 3.2 > 0.55 && (t % 3.2) / 3.2 < 0.7 ? 0.012 : 0);
    steam.forEach((s, i) => {
      const k = ((t * 0.22 + i / steam.length) % 1);
      s.position.set(0.62 + Math.sin(t * 0.8 + i * 2) * 0.03 * (1 + k * 2), DY + 0.22 + k * 0.5, -2.38);
      s.scale.setScalar(0.08 + k * 0.16); s.material.opacity = idle ? Math.sin(k * Math.PI) * 0.4 : 0;
    });
    blinkers.forEach(b => { b.m.material.opacity = (idle ? 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * b.speed + b.phase)) ** 3 : 1) * (1 - wide); });
    catBody.scale.y = 0.72 + (idle ? Math.sin(t * 1.3) * 0.02 : 0);
    outsideLook(cur);
    const glowK = state.step_done ? Math.max(0, 1 - (t - beat) * 0.6) : 0;
    screenLight.color.copy(ACCENT).lerp(new THREE.Color('#9fd0ff'), 0.6).lerp(OK, state.step_done ? 0.7 : 0);
    // outside the room's lights are low and the screen is what lights it, flickering a little (steady with reduced motion)
    const f = idle ? flicker(t) : 0, low = 1 - night * 0.8;
    screenLight.intensity = (1.2 + glowK * 2.5) * (1 + night * 9) * (1 + night * f * 1.2); screenLight.distance = 3.2 + night * 4.5;
    lampLight.intensity = (9 + glowK * 4) * low; warm.intensity = (3.5 + glowK * 1.5) * low;
    fairy.intensity = 2.2 * (1 - night * 0.55); room.intensity = 3 * low; hemi.intensity = 1.5 * (1 - night * 0.55);
    bulbs.material.color.set('#ffd58a').multiplyScalar(1 - night * 0.35);
    glass.material.opacity = night * (0.12 + f * 0.5); halo.material.opacity = night * (0.8 + f * 1.8); screenGlow.material.opacity = night * (0.45 + f * 1.2);
    if (wide > 0) driveCars(t);
    drawScreen(t);
    place(t);
    stars.material.opacity = (idle ? 0.85 + 0.15 * Math.sin(t * 0.5) : 1) * (1 - wide);
    if (shadowDirty) { renderer.shadowMap.needsUpdate = true; shadowDirty = false; }
    renderer.render(scene, camera);
    dirty = false;
    if (moving) schedule();
  }
  let shadowDirty = true;
  function keyName() { const n = (state.key && state.key[1] || '').toLowerCase(); return n.indexOf('right') >= 0 ? 'right' : n.charAt(0) === 'f' ? 'f5' : 'left'; }
  function schedule() { if (!running) { running = true; requestAnimationFrame(frame); } }
  function wake() { dirty = true; schedule(); }
  addEventListener('resize', size);
  document.addEventListener('visibilitychange', () => { last = 0; if (!document.hidden) wake(); });
  still.addEventListener && still.addEventListener('change', wake);
  size();
  return {
    set: function (s) {
      const was = state;
      state = s; held = s.step === 'try' && s.talk === 'listening';
      const next = FRAMES[s.step] || FRAMES.welcome;
      if (s.step_done && !was.step_done) beat = clock;
      if (next !== aim) {
        aim = next;
        fly(next);
        if (was.copy === undefined || still.matches) {   // the first framing, or reduced motion: a cut, straight to the last beat
          let end = next; while (end.then) end = FRAMES[end.then];
          to = end; flight = 1; Object.assign(cur, end);
        }
      }
      shadowDirty = true;
      wake();
    }
  };
}
