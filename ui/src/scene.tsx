// The 3D backdrop of the sign-in and setup screens: the flame logo, a graphics card and the things students make.
// Loaded only on those screens (three.js is heavy), coloured from the app's accent, still when motion is off.
import { useEffect, useRef } from "react";
import * as THREE from "three";

export type Layout = "hero" | "around";    // hero: logo big on the left half; around: everything to the edges

const box = (w: number, h: number, d: number, m: THREE.Material, x = 0, y = 0, z = 0) => {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
  mesh.position.set(x, y, z);
  return mesh;
};

function flameShape(s: number) {
  const p = new THREE.Shape();
  p.moveTo(0.15 * s, 1.7 * s);
  p.bezierCurveTo(0.3 * s, 0.95 * s, 1.2 * s, 0.5 * s, 1.2 * s, -0.45 * s);
  p.bezierCurveTo(1.2 * s, -1.2 * s, 0.65 * s, -1.65 * s, 0, -1.65 * s);
  p.bezierCurveTo(-0.65 * s, -1.65 * s, -1.2 * s, -1.2 * s, -1.2 * s, -0.5 * s);
  p.bezierCurveTo(-1.2 * s, 0.05 * s, -0.9 * s, 0.5 * s, -0.6 * s, 0.8 * s);
  p.bezierCurveTo(-0.6 * s, 0.4 * s, -0.4 * s, 0.15 * s, -0.1 * s, 0.1 * s);
  p.bezierCurveTo(0.25 * s, 0.55 * s, 0.4 * s, 1.1 * s, 0.15 * s, 1.7 * s);
  return p;
}

function build() {
  const accent = new THREE.MeshStandardMaterial({ metalness: 0.35, roughness: 0.28 });
  const glow = new THREE.MeshStandardMaterial({ metalness: 0.1, roughness: 0.4 });
  const dark = new THREE.MeshStandardMaterial({ color: 0x23263a, metalness: 0.6, roughness: 0.35 });
  const metal = new THREE.MeshStandardMaterial({ color: 0xaab0c8, metalness: 0.9, roughness: 0.25 });
  const gold = new THREE.MeshStandardMaterial({ color: 0xf2c14e, metalness: 0.9, roughness: 0.3 });
  const paper = new THREE.MeshStandardMaterial({ color: 0xf4f5fb, metalness: 0, roughness: 0.7 });
  const wire = new THREE.LineBasicMaterial({ transparent: true, opacity: 0.8 });

  const logo = new THREE.Group();
  const extrude = (shape: THREE.Shape, depth: number, m: THREE.Material) => {
    const g = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: true, bevelSize: 0.1, bevelThickness: 0.14, bevelSegments: 5, curveSegments: 40 });
    g.translate(0, 0, -depth / 2);
    return new THREE.Mesh(g, m);
  };
  logo.add(extrude(flameShape(1), 0.5, accent));
  const inner = extrude(flameShape(0.46), 0.66, glow);
  inner.position.set(0.02, -0.78, 0);
  logo.add(inner);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(2.35, 0.045, 12, 120), accent);
  ring.rotation.x = Math.PI / 2.35;
  logo.add(ring);

  const gpu = new THREE.Group();
  gpu.add(box(3, 1.45, 0.32, dark), box(2.8, 0.09, 0.34, accent, 0, 0.62, 0), box(0.12, 1.65, 0.1, metal, -1.58, 0, 0),
    box(1.5, 0.14, 0.08, gold, -0.35, -0.8, 0));
  const fans: THREE.Group[] = [-0.7, 0.72].map(x => {
    const fan = new THREE.Group();
    for (let i = 0; i < 9; i++) {
      const blade = box(0.17, 0.42, 0.03, metal, 0, 0.27, 0);
      blade.rotation.y = 0.5;
      const arm = new THREE.Group();
      arm.rotation.z = (i / 9) * Math.PI * 2;
      arm.add(blade);
      fan.add(arm);
    }
    const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.13, 0.12, 24), accent);
    hub.rotation.x = Math.PI / 2;
    fan.add(hub);
    fan.position.set(x, -0.02, 0.2);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(0.54, 0.035, 10, 48), metal);
    rim.position.copy(fan.position);
    gpu.add(rim, fan);
    return fan;
  });

  const cube = new THREE.Group();                     // a scene being modelled: solid core inside its wireframe
  cube.add(box(0.8, 0.8, 0.8, accent));
  cube.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1.35, 1.35, 1.35)), wire));

  const notebook = new THREE.Group();                 // a notebook page with lines of code
  notebook.add(box(1.5, 1.9, 0.08, paper));
  [0.9, 0.6, 1.05, 0.45, 0.8, 0.65].forEach((w, i) => notebook.add(box(w, 0.1, 0.03, i % 3 ? dark : accent, -0.58 + w / 2 + (i % 3 === 2 ? 0.16 : 0), 0.65 - i * 0.26, 0.06)));

  const film = new THREE.Group();                     // three rendered frames
  [0, 1, 2].forEach(i => {
    const f = new THREE.Group();
    f.add(box(1.15, 0.82, 0.05, paper), box(0.98, 0.64, 0.02, dark, 0, 0, 0.035));
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.13, 24, 16), i === 1 ? glow : accent);
    ball.position.set(-0.28 + i * 0.28, -0.08 + (i === 1 ? 0.16 : 0), 0.1);
    f.add(ball);
    f.position.set(i * 0.42, i * 0.28, -i * 0.5);
    film.add(f);
  });

  const gem = new THREE.Mesh(new THREE.IcosahedronGeometry(0.6, 0), glow);
  const knot = new THREE.Mesh(new THREE.TorusKnotGeometry(0.4, 0.13, 100, 16), accent);

  const n = 260, at = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) at.set([(Math.random() - 0.5) * 30, (Math.random() - 0.5) * 18, -4 - Math.random() * 9], i * 3);
  const dots = new THREE.BufferGeometry();
  dots.setAttribute("position", new THREE.BufferAttribute(at, 3));
  const stars = new THREE.Points(dots, new THREE.PointsMaterial({ size: 0.055, transparent: true, opacity: 0.8 }));

  const grid = new THREE.GridHelper(60, 40);
  grid.position.set(0, -4.4, -24);
  (grid.material as THREE.Material).transparent = true;
  (grid.material as THREE.Material).opacity = 0.28;

  const recolour = () => {
    const css = getComputedStyle(document.documentElement);
    const c = new THREE.Color(css.getPropertyValue("--fl").trim() || "#0F9F8F");
    accent.color.copy(c);
    const hot = c.clone().offsetHSL(0.09, 0.05, 0.16);
    glow.color.copy(hot);
    glow.emissive.copy(hot).multiplyScalar(0.28);
    wire.color.copy(c);
    (stars.material as THREE.PointsMaterial).color.copy(c);
    (grid.material as THREE.LineBasicMaterial).color.copy(c);
    (grid.material as THREE.LineBasicMaterial).vertexColors = false;
    (grid.material as THREE.Material).needsUpdate = true;
  };
  return { logo, gpu, fans, cube, notebook, film, gem, knot, stars, grid, recolour };
}

export default function Scene({ layout }: { layout: Layout }) {
  const host = useRef<HTMLDivElement>(null);
  const place = useRef(layout);
  const redraw = useRef(() => {});
  place.current = layout;
  useEffect(() => { redraw.current(); }, [layout]);

  useEffect(() => {
    const el = host.current!;
    let renderer: THREE.WebGLRenderer;
    try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }); }
    catch { return; }                                   // no WebGL: the screens work without the backdrop
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
    const parts = build();
    const { logo, gpu, fans, cube, notebook, film, gem, knot, stars, grid } = parts;
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(3, 5, 6);
    const back = new THREE.DirectionalLight(0x8aa4ff, 1.4);
    back.position.set(-6, -1, 2);
    scene.add(new THREE.AmbientLight(0xffffff, 0.75), key, back, logo, gpu, cube, notebook, film, gem, knot, stars, grid);

    const items = [logo, gpu, cube, notebook, film, gem, knot];
    const home = items.map(() => new THREE.Vector3());
    // positions in fractions of the half-width and half-height of the view, so they fit any window shape
    const SPOTS: Record<Layout, [number, number, number, number][]> = {        // x, y, z, scale
      // the headline sits bottom-left, so nothing goes there
      hero: [[-0.56, 0.28, 0, 0.9], [-0.15, -0.14, 0.2, 0.68], [-0.88, 0.68, -0.5, 0.7], [-0.14, 0.62, -1.2, 0.6],
             [-0.9, -0.12, -1.4, 0.7], [0.96, 0.86, -1, 0.7], [-0.04, -0.7, -0.5, 0.7]],
      around: [[-0.8, 0.28, -0.6, 0.72], [0.76, -0.56, -0.4, 0.78], [-0.78, -0.6, -0.5, 0.8], [0.8, 0.38, -0.8, 0.72],
               [-0.5, 0.74, -1.6, 0.7], [0.5, 0.76, -1, 0.7], [0.46, -0.8, -0.8, 0.75]],
    };
    const arrange = () => {
      const halfH = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.position.z;
      const halfW = halfH * camera.aspect;
      const fit = THREE.MathUtils.clamp(halfW / 7, 0.55, 1.1);
      SPOTS[place.current].forEach(([x, y, z, s], i) => {
        home[i].set(x * halfW, y * halfH, z);
        items[i].scale.setScalar(s * fit);
      });
    };

    const pointer = { x: 0, y: 0 };
    const eased = { x: 0, y: 0 };
    const moved = (e: PointerEvent) => { pointer.x = e.clientX / innerWidth - 0.5; pointer.y = e.clientY / innerHeight - 0.5; };
    window.addEventListener("pointermove", moved);

    const calm = matchMedia("(prefers-reduced-motion: reduce)");
    const still = () => calm.matches || document.documentElement.dataset.motion === "off";
    let t = 0.6, last = performance.now(), frame = 0;
    const draw = () => {
      eased.x += (pointer.x - eased.x) * 0.05;
      eased.y += (pointer.y - eased.y) * 0.05;
      camera.position.x = eased.x * 1.6;
      camera.position.y = -eased.y * 1.1;
      camera.lookAt(0, 0, 0);
      items.forEach((o, i) => o.position.set(home[i].x, home[i].y + Math.sin(t * 0.9 + i * 1.7) * 0.16, home[i].z));
      logo.rotation.y = Math.sin(t * 0.55) * 0.75 + eased.x * 0.9;
      logo.children[2].rotation.z = t * 0.6;
      gpu.rotation.set(0.18 + Math.sin(t * 0.5) * 0.1, 0.5 + Math.sin(t * 0.4) * 0.3, -0.12);
      fans.forEach((f, i) => (f.rotation.z = -t * (6 + i)));
      cube.rotation.set(t * 0.35, t * 0.5, 0);
      notebook.rotation.set(0.08, -0.45 + Math.sin(t * 0.45) * 0.25, 0.1);
      film.rotation.set(0.1, 0.35 + Math.sin(t * 0.35) * 0.2, -0.08);
      gem.rotation.set(t * 0.4, t * 0.3, 0);
      knot.rotation.set(t * 0.3, t * 0.45, 0);
      stars.rotation.z = t * 0.012;
      grid.position.z = -24 + ((t * 0.45) % 1.5);
      renderer.render(scene, camera);
    };
    const loop = (now: number) => {
      t += Math.min(now - last, 50) / 1000;
      last = now;
      draw();
      frame = still() ? 0 : requestAnimationFrame(loop);
    };
    const wake = () => { if (!frame) { last = performance.now(); frame = requestAnimationFrame(loop); } };

    const resize = () => {
      const w = el.clientWidth || innerWidth, h = el.clientHeight || innerHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.position.z = 11;
      camera.updateProjectionMatrix();
      arrange();
      draw();
    };
    redraw.current = () => { arrange(); draw(); wake(); };
    // the accent, theme and animation switch are all attributes on <html>
    const watch = new MutationObserver(() => { parts.recolour(); draw(); wake(); });
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ["style", "data-theme", "data-motion"] });
    window.addEventListener("resize", resize);
    parts.recolour();
    resize();
    wake();

    return () => {
      cancelAnimationFrame(frame);
      redraw.current = () => {};
      watch.disconnect();
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", moved);
      scene.traverse(o => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        ([] as THREE.Material[]).concat(m.material ?? []).forEach(x => x.dispose());
      });
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    };
  }, []);

  return <div ref={host} className="scene3d" aria-hidden="true" />;
}
