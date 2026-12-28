"use strict";
/* Draws the 3D diagrams that RioFlow describes (desktop/scene3d.py checks them). It runs inside the sealed frame of an artifact. */

const THREE_AT = "https://cdn.jsdelivr.net/npm/three@0.180.0/";
const scene3d = json => `<style>html,body{height:100%}body{min-height:420px;background:#0b0e14;overflow:hidden;position:relative}canvas{display:block;touch-action:none}
.lbl{color:#e6e9ef;font:12px system-ui;background:#0b0f16cc;border:1px solid #2a3242;padding:1px 7px;border-radius:6px;white-space:nowrap}.lbl.big{font-size:16px;background:none;border:0}</style>
<script type="application/json" id="scene">${json.replace(/</g, "\\u003c")}<\/script>
<script type="importmap">{"imports":{"three":"${THREE_AT}build/three.module.js","three/addons/":"${THREE_AT}examples/jsm/"}}<\/script>
<script type="module">(${async function draw() {
  let THREE, OrbitControls, CSS2DRenderer, CSS2DObject;
  try {
    THREE = await import("three"); ({ OrbitControls } = await import("three/addons/controls/OrbitControls.js"));
    ({ CSS2DRenderer, CSS2DObject } = await import("three/addons/renderers/CSS2DRenderer.js"));
  } catch { return rioSays({ error: "The 3D tool couldn't be loaded. It needs the internet." }); }
  const spec = JSON.parse(document.getElementById("scene").textContent), V = (x, y, z) => new THREE.Vector3(x, y, z);
  const renderer = new THREE.WebGLRenderer({ antialias: true }), labels = new CSS2DRenderer(), scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(50, 1, 0.05, 900);
  renderer.setPixelRatio(Math.min(2, devicePixelRatio)); document.body.append(renderer.domElement);
  labels.domElement.style.cssText = "position:absolute;inset:0;pointer-events:none"; document.body.append(labels.domElement);
  const controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true;
  scene.background = new THREE.Color("#0b0e14"); scene.add(new THREE.HemisphereLight("#cfe0ff", "#0b0d12", 1.4));
  const sun = new THREE.DirectionalLight("#ffffff", 2.2); sun.position.set(6, 12, 8); scene.add(sun);
  const all = new THREE.Group(), moves = []; scene.add(all);
  const write = (text, at, cls = "") => { const d = document.createElement("div"); d.className = "lbl " + cls; d.textContent = text; const o = new CSS2DObject(d); o.position.copy(at); all.add(o); };
  const shape = (s, [w, h, d]) => ({ sphere: () => new THREE.SphereGeometry(w / 2, 32, 24), cylinder: () => new THREE.CylinderGeometry(w / 2, w / 2, h, 32), cone: () => new THREE.ConeGeometry(w / 2, h, 32),
    torus: () => new THREE.TorusGeometry(w / 2, Math.max(0.03, h / 6), 16, 64), plane: () => new THREE.BoxGeometry(w, 0.03, d), capsule: () => new THREE.CapsuleGeometry(w / 2, Math.max(0.01, h - w), 8, 24) }[s] || (() => new THREE.BoxGeometry(w, h, d)))();
  const places = {}, middle = id => places[id].reduce((a, b) => a.add(b), V(0, 0, 0)).divideScalar(places[id].length);
  for (const o of spec.objects) {
    places[o.id] = Array.from({ length: o.repeat }, (_, k) => V(...o.position.map((p, i) => p + o.spacing[i] * (k - (o.repeat - 1) / 2))));
    if (o.shape !== "text") for (const [k, p] of places[o.id].entries()) {
      const m = new THREE.Mesh(shape(o.shape, o.size), new THREE.MeshStandardMaterial({ color: o.color, emissive: o.color, emissiveIntensity: 0.12, roughness: 0.4, transparent: o.opacity < 1, opacity: o.opacity }));
      m.position.copy(p); all.add(m);
      const move = { spin: t => { m.rotation.y = t; }, pulse: t => m.scale.setScalar(1 + 0.08 * Math.sin(t * 3 - k * 0.35)), bob: t => { m.position.y = p.y + 0.15 * Math.sin(t * 2 - k * 0.35); },
        orbit: t => m.position.set(p.x + Math.cos(t + k * 0.35) * 0.4, p.y, p.z + Math.sin(t + k * 0.35) * 0.4) }[o.animate];
      if (move) moves.push(move);
    }
    if (o.label) { const top = Math.max(...places[o.id].map(p => p.y)); write(o.label, middle(o.id).setY(o.shape === "text" ? top : top + o.size[o.shape === "sphere" ? 0 : 1] / 2 + 0.35), o.shape === "text" ? "big" : ""); }
  }
  for (const l of spec.links) {
    const a = middle(l.from), b = middle(l.to), curve = new THREE.QuadraticBezierCurve3(a, a.clone().lerp(b, 0.5).add(V(0, 0.25 + a.distanceTo(b) * 0.06, 0)), b);
    if (l.all_copies) {
      const ends = places[l.from].flatMap(p => places[l.to].flatMap(q => [p, q])).slice(0, 4800);
      all.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(ends), new THREE.LineBasicMaterial({ color: l.color, transparent: true, opacity: 0.3 })));
    } else {
      const paint = new THREE.MeshBasicMaterial({ color: l.color }), tip = new THREE.Mesh(new THREE.ConeGeometry(0.09, 0.25, 16), paint), way = curve.getTangent(0.8);
      tip.position.copy(curve.getPoint(0.8)); tip.quaternion.setFromUnitVectors(V(0, 1, 0), way);
      all.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 40, 0.025, 8), paint), tip);
    }
    if (l.flow) for (const start of [0, 0.33, 0.66]) {
      const dot = new THREE.Mesh(new THREE.SphereGeometry(0.07, 12, 8), new THREE.MeshBasicMaterial({ color: l.color })); all.add(dot);
      moves.push(t => dot.position.copy(curve.getPoint((t * 0.35 + start) % 1)));
    }
    if (l.label) write(l.label, curve.getPoint(0.5).add(V(0, 0.25, 0)));
  }
  if (spec.surface) {
    const { z, range, color } = spec.surface;
    const f = new Function("x", "y", "t", "return (" + z.replace(/\^/g, "**").replace(/[a-z]\w*/g, w => ({ x: "x", y: "y", t: "t", pi: "Math.PI", e: "Math.E" }[w] || "Math." + w)) + ")");
    const g = new THREE.PlaneGeometry(2 * range, 2 * range, 80, 80); g.rotateX(-Math.PI / 2);
    const at = g.attributes.position, form = t => { for (let i = 0; i < at.count; i++) { const h = f(at.getX(i), -at.getZ(i), t); at.setY(i, Number.isFinite(h) ? Math.max(-50, Math.min(50, h)) : 0); } at.needsUpdate = true; g.computeVertexNormals(); };
    form(0); all.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color, side: THREE.DoubleSide, roughness: 0.5 })));
    if (/\bt\b/.test(z)) moves.push(form);
  }
  const box = new THREE.Box3().setFromObject(all), size = Math.max(4, box.getSize(V(0, 0, 0)).length()), centre = box.getCenter(V(0, 0, 0));
  controls.target.copy(centre); camera.position.copy(centre).add(V(0.35, 0.45, 1).normalize().multiplyScalar(size * 1.05));
  const grid = new THREE.GridHelper(Math.ceil(size * 2), Math.ceil(size * 2), "#1f2a3a", "#141b27"); grid.position.y = box.min.y - 0.4; scene.add(grid);
  const fit = () => { const w = innerWidth, h = Math.max(200, innerHeight); renderer.setSize(w, h); labels.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix(); };
  addEventListener("resize", fit); fit();
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  for (const m of moves) m(0);
  renderer.setAnimationLoop(ms => { if (!calm) for (const m of moves) m(ms / 1000); controls.update(); renderer.render(scene, camera); labels.render(scene, camera); });
}})()<\/script>`;
