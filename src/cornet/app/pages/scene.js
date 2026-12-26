/* Cornet's 3D helper: cornetScene(container) -> {scene, group, add, onFrame}. Lights, camera fitted to what was added, resize,
   drag to rotate, wheel/pinch to zoom, slow spin until the user touches it. Written for Cornet; needs THREE. */
function cornetScene(container, opts) {
  opts = opts || {};
  const dark = matchMedia('(prefers-color-scheme: dark)').matches;
  const renderer = new THREE.WebGLRenderer({antialias: true, alpha: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);
  renderer.domElement.style.cssText = 'display:block;width:100%;height:100%;touch-action:none;cursor:grab';
  const scene = new THREE.Scene();
  if (opts.background !== null) scene.background = new THREE.Color(opts.background || (dark ? 0x1a1a17 : 0xffffff));
  scene.add(new THREE.HemisphereLight(0xffffff, dark ? 0x333333 : 0x9a9a90, 0.9));
  const key = new THREE.DirectionalLight(0xffffff, 1.4); key.position.set(3, 5, 4); scene.add(key);
  const rim = new THREE.DirectionalLight(0x4fbef3, 0.5); rim.position.set(-4, 2, -3); scene.add(rim);
  const group = new THREE.Group(); scene.add(group);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 1000);
  let distance = 5, spin = opts.spin !== false, frames = [];
  // What the camera frames: everything except floors and backdrops (marked userData.ground, a GridHelper, or something far
  // wider than the rest), so a big ground plane does not shrink the model to a speck.
  function framed() {
    const boxes = group.children.map(c => new THREE.Box3().setFromObject(c));
    const extent = b => b.getSize(new THREE.Vector3()).length();
    const sizes = boxes.map(extent).filter(x => x > 0).sort((a, b) => a - b);
    const typical = sizes.length ? sizes[Math.floor((sizes.length - 1) / 2)] : 0;   // the lower median: with two objects, the smaller one
    const keep = group.children.filter((c, i) => !(c.userData.ground || c.isGridHelper || (sizes.length > 1 && extent(boxes[i]) > typical * 8)));
    return keep.length ? keep : group.children;
  }
  function fit() {
    const box = new THREE.Box3();
    framed().forEach(c => box.union(new THREE.Box3().setFromObject(c)));
    const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
    group.children.forEach(c => c.position.sub(mid));   // centre the model on the pivot
    const radius = Math.max(size.length() / 2, 0.01);
    distance = radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 0.9;
    camera.near = radius / 100; camera.far = Math.max(distance + radius * 20, 2000); camera.updateProjectionMatrix();
    group.rotation.set(0.35, -0.6, 0);
  }
  function size() {
    const w = container.clientWidth || 600, h = container.clientHeight || 400;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  new ResizeObserver(size).observe(container); size();
  const el = renderer.domElement, pointers = new Map(); let pinch = 0;
  el.addEventListener('pointerdown', e => { el.setPointerCapture(e.pointerId); pointers.set(e.pointerId, e); spin = false; el.style.cursor = 'grabbing'; });
  el.addEventListener('pointerup', e => { pointers.delete(e.pointerId); pinch = 0; el.style.cursor = 'grab'; });
  el.addEventListener('pointermove', e => {
    const last = pointers.get(e.pointerId); if (!last) return;
    pointers.set(e.pointerId, e);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()], d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
      if (pinch) distance = Math.min(Math.max(distance * pinch / d, 0.2), 1e4); pinch = d;
    } else {
      group.rotation.y += (e.clientX - last.clientX) * 0.01;
      group.rotation.x = Math.max(-1.5, Math.min(1.5, group.rotation.x + (e.clientY - last.clientY) * 0.01));
    }
  });
  el.addEventListener('wheel', e => { e.preventDefault(); distance = Math.min(Math.max(distance * Math.exp(e.deltaY * 0.001), 0.2), 1e4); }, {passive: false});
  let fitted = false, t0 = performance.now();
  renderer.setAnimationLoop(() => {
    if (!fitted && group.children.length) { fit(); fitted = true; }
    const t = (performance.now() - t0) / 1000;
    if (spin) group.rotation.y += 0.004;
    frames.forEach(f => f(t));
    camera.position.set(0, 0, distance); camera.lookAt(0, 0, 0);
    renderer.render(scene, camera);
  });
  return {scene, group, camera, renderer, add: o => group.add(o), onFrame: f => frames.push(f)};
}
