// Voice-reactive orb behind the Record button (three.js r170, decorative: the canvas is aria-hidden).
// Follows the renderer rules: capped pixel ratio, setAnimationLoop, sRGB output + ACES tone mapping,
// projection update on resize, full dispose on page exit, and prefers-reduced-motion respected.
import {
  WebGLRenderer, Scene, PerspectiveCamera, IcosahedronGeometry, MeshPhysicalMaterial, Mesh,
  HemisphereLight, DirectionalLight, Color, SRGBColorSpace, ACESFilmicToneMapping,
} from "three";

const IDLE = new Color("#b9b2a8");
const LIVE = new Color("#c4492f");

export function createOrb(canvas) {
  let renderer;
  try {
    renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "default" });
  } catch (e) {
    return null; // no WebGL: the page falls back to the flat button
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.setClearColor(0x000000, 0);

  const scene = new Scene();
  const camera = new PerspectiveCamera(35, 1, 0.1, 50);
  camera.position.set(0, 0, 6.2);

  scene.add(new HemisphereLight(0xffffff, 0x333333, 1.6));
  const key = new DirectionalLight(0xffffff, 2.2);
  key.position.set(2.5, 3, 4);
  scene.add(key);
  const rim = new DirectionalLight(0xffd2b8, 1.2);
  rim.position.set(-3, -1.5, -2);
  scene.add(rim);

  // Non-indexed geometry: duplicated vertices share a position, so position-based displacement
  // moves them together and the surface never cracks.
  const geometry = new IcosahedronGeometry(1.35, 10);
  const pos = geometry.attributes.position;
  const base = Float32Array.from(pos.array);
  const material = new MeshPhysicalMaterial({
    color: IDLE.clone(), roughness: 0.32, metalness: 0.05, clearcoat: 0.6, clearcoatRoughness: 0.3,
    transparent: true, opacity: 0.92,
  });
  const mesh = new Mesh(geometry, material);
  scene.add(mesh);

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let level = 0, target = 0, recording = false, running = false, last = 0;

  function resize() {
    const w = canvas.clientWidth || 200, h = canvas.clientHeight || 200;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();      // must follow any aspect change
    renderer.setSize(w, h, false);
  }

  function displace(t) {
    const amp = 0.035 + level * 0.42;
    for (let i = 0; i < pos.count; i++) {
      const x = base[i * 3], y = base[i * 3 + 1], z = base[i * 3 + 2];
      const n = Math.sin(x * 2.1 + t * 1.3) * Math.sin(y * 2.4 + t * 1.1) * Math.sin(z * 1.9 + t * 0.9)
              + 0.5 * Math.sin(x * 4.3 - t * 2.2 + y * 3.1) * Math.cos(z * 3.7 + t * 1.7);
      const k = 1 + amp * n;
      pos.array[i * 3] = x * k; pos.array[i * 3 + 1] = y * k; pos.array[i * 3 + 2] = z * k;
    }
    pos.needsUpdate = true;
    // Normals stay radial (the icosphere's own smooth normals): cheaper than recomputing them every
    // frame, and avoids the faceted look computeVertexNormals gives on non-indexed geometry.
  }

  function frame(time) {
    const t = time / 1000;
    // idle: ~20 fps breathing; recording: full rate
    if (!recording && time - last < 50) return;
    last = time;
    level += (target - level) * 0.25;
    material.color.lerp(recording ? LIVE : IDLE, 0.08);
    displace(t);
    mesh.rotation.y = t * 0.25;
    mesh.rotation.x = Math.sin(t * 0.3) * 0.2;
    renderer.render(scene, camera);
  }

  function renderStatic() {
    level = recording ? 0.15 : 0;
    material.color.copy(recording ? LIVE : IDLE);
    displace(0.7);
    renderer.render(scene, camera);
  }

  function start() {
    if (running || reduceMotion.matches || document.hidden) return renderStatic();
    running = true;
    renderer.setAnimationLoop(frame);
  }
  function stop() {
    running = false;
    renderer.setAnimationLoop(null);
  }

  const onVisibility = () => (document.hidden ? stop() : start());
  const onMotion = () => { stop(); start(); };
  const ro = new ResizeObserver(() => { resize(); if (!running) renderStatic(); });
  ro.observe(canvas);
  document.addEventListener("visibilitychange", onVisibility);
  reduceMotion.addEventListener("change", onMotion);
  window.addEventListener("pagehide", dispose, { once: true });

  function dispose() {
    stop();
    ro.disconnect();
    document.removeEventListener("visibilitychange", onVisibility);
    reduceMotion.removeEventListener("change", onMotion);
    geometry.dispose();
    material.dispose();
    renderer.dispose();
  }

  resize();
  start();

  return {
    setRecording(on) { recording = on; if (!on) target = 0; if (!running) renderStatic(); },
    setLevel(v) { target = Math.max(0, Math.min(1, v)); },
    dispose,
  };
}
