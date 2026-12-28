import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

const $ = (id) => document.getElementById(id);
const canvas = $('view');
const status = $('status');

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
} catch {
  status.textContent = "This browser can't show 3D.";
  throw new Error('WebGL is not available');
}
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.xr.enabled = true;
renderer.toneMapping = THREE.NeutralToneMapping;

const scene = new THREE.Scene();
const background = new THREE.Color('#15171a');
scene.background = background;
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.35;
const key = new THREE.DirectionalLight('#fff1dd', 2.2);
key.position.set(-0.6, 1.5, 1.2);
scene.add(key);

// The models are life size, in metres.
const camera = new THREE.PerspectiveCamera(32, 1, 0.01, 20);
const head = new THREE.Group();
scene.add(head);

const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.enablePan = false;
controls.minDistance = 0.22;
controls.maxDistance = 1.6;

const layers = {};

// Drawing depth first keeps a half-faded layer from showing its own far side.
function makeLayer(mesh, order) {
  const depth = new THREE.Mesh(mesh.geometry, new THREE.MeshBasicMaterial({ colorWrite: false }));
  mesh.material.depthFunc = THREE.LessEqualDepth;
  depth.renderOrder = order;
  mesh.renderOrder = order + 1;
  mesh.add(depth);
  return {
    set(amount) {
      mesh.visible = amount > 0.005;
      const faded = amount < 0.995;
      if (mesh.material.transparent !== faded) {
        mesh.material.transparent = faded;
        mesh.material.needsUpdate = true;
      }
      // Transparent things are drawn after solid ones, so the depth pass has to
      // join them or it would hide the layers inside.
      depth.material.transparent = faded;
      mesh.material.opacity = amount;
    },
  };
}

let dirty = true;
let fitted = 0;
function resize() {
  if (renderer.xr.isPresenting) return;
  const w = innerWidth, h = innerHeight;
  renderer.setSize(w, h, false);
  // Keep the head in the space between the title and the controls.
  const top = 80, bottom = $('panel').offsetHeight + 8;
  const free = Math.max(h - top - bottom, 120);
  camera.aspect = w / h;
  camera.setViewOffset(w, h, 0, (bottom - top) / 2, w, h);
  const fit = Math.min(free, w * 0.95) / h;
  const distance = 0.24 / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * fit);
  controls.maxDistance = Math.max(1.6, distance * 1.4);
  const from = camera.position.clone().sub(controls.target);
  if (from.lengthSq() < 1e-6) from.set(0.62, 0.14, 0.8);
  // Refit to the new window, but keep however far the visitor has zoomed.
  const zoom = fitted ? from.length() / fitted : 1;
  fitted = distance;
  camera.position.copy(controls.target).add(from.setLength(distance * zoom));
  camera.updateProjectionMatrix();
  dirty = true;
}
controls.target.set(0, 0.08, 0);
camera.position.copy(controls.target);
controls.addEventListener('change', () => { dirty = true; });

function apply() {
  for (const name of ['skin', 'brain']) layers[name]?.set($(name).value / 100);
  head.rotation.y = renderer.xr.isPresenting ? placedAngle + THREE.MathUtils.degToRad($('turn').value) : 0;
  head.scale.setScalar(renderer.xr.isPresenting ? $('size').value / 100 : 1);
  dirty = true;
}
let placedAngle = 0;
for (const id of ['skin', 'brain', 'turn', 'size']) $(id).addEventListener('input', apply);

new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).load('models/head.glb', ({ scene: model }) => {
  // Collect first: makeLayer adds meshes while we would still be walking.
  const meshes = [];
  model.traverse((o) => { if (o.isMesh) meshes.push(o); });
  for (const mesh of meshes) {
    const name = mesh.material.name;
    if (name === 'brain') layers.brain = makeLayer(mesh, 10);
    if (name === 'skin') layers.skin = makeLayer(mesh, 20);
  }
  head.add(model);
  status.hidden = true;
  apply();
  resize();
}, undefined, () => { status.textContent = "The model didn't load. Try reloading the page."; });

addEventListener('resize', resize);
resize();

// --- In your room ---------------------------------------------------------

const hits = new THREE.Mesh(
  new THREE.RingGeometry(0.07, 0.08, 48).rotateX(-Math.PI / 2),
  new THREE.MeshBasicMaterial({ color: '#e2a45c' }),
);
hits.matrixAutoUpdate = false;
hits.visible = false;
scene.add(hits);

let hitSource = null;
let pageCamera = null;

function leaveAR() {
  hitSource = null;
  hits.visible = false;
  document.body.classList.remove('in-ar');
  scene.background = background;
  head.visible = true;
  head.position.set(0, 0, 0);
  controls.enabled = true;
  // In AR the phone moves the camera and changes its lens; put both back.
  if (pageCamera) camera.copy(pageCamera);
  pageCamera = null;
  apply();
  resize();
}

async function enterAR() {
  const session = await navigator.xr.requestSession('immersive-ar', {
    requiredFeatures: ['hit-test', 'dom-overlay'],
    domOverlay: { root: $('ui') },
  });
  session.addEventListener('end', () => setTimeout(leaveAR));
  document.body.classList.add('in-ar');
  $('place').hidden = false;
  scene.background = null;
  head.visible = false;
  controls.enabled = false;
  pageCamera = camera.clone();
  camera.clearViewOffset();
  renderer.xr.setReferenceSpaceType('local');
  await renderer.xr.setSession(session);
  const viewer = await session.requestReferenceSpace('viewer');
  hitSource = await session.requestHitTestSource({ space: viewer });
  session.addEventListener('select', () => {
    if (!hits.visible) return;
    head.position.setFromMatrixPosition(hits.matrix);
    // Turn the face towards whoever placed it.
    const eye = renderer.xr.getCamera().position;
    placedAngle = Math.atan2(eye.x - head.position.x, eye.z - head.position.z);
    head.visible = true;
    $('place').hidden = true;
    apply();
  });
}

// Touching the sliders shouldn't also move the head.
$('panel').addEventListener('beforexrselect', (e) => e.preventDefault());
$('leave').addEventListener('click', () => renderer.xr.getSession()?.end());
// A second tap while AR is starting would fail and take the first start down with it.
let starting = false;
$('android').addEventListener('click', () => {
  if (starting || renderer.xr.isPresenting) return;
  starting = true;
  enterAR().catch(() => {
    renderer.xr.getSession()?.end();
    leaveAR();
    status.textContent = "AR didn't start on this phone.";
    status.hidden = false;
  }).finally(() => { starting = false; });
});

(async () => {
  const iphone = document.createElement('a').relList.supports('ar');
  const webxr = !iphone && await navigator.xr?.isSessionSupported('immersive-ar').catch(() => false);
  $('ios').hidden = $('ios-hint').hidden = !iphone;
  $('android').hidden = !webxr;
  $('no-ar-hint').hidden = iphone || !!webxr;
  // Other iPhone browsers don't offer Apple's AR viewer. iPads call themselves Macs, but have a touch screen.
  const apple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  if (apple) $('no-ar-hint').textContent = 'To see it in your room, open this page in Safari.';
  else if (/Android/.test(navigator.userAgent)) $('no-ar-hint').textContent = 'To see it in your room, open this page in Chrome on a phone with AR.';
  resize();
})();

renderer.setAnimationLoop((_, frame) => {
  if (frame && hitSource) {
    const pose = frame.getHitTestResults(hitSource)[0]?.getPose(renderer.xr.getReferenceSpace());
    hits.visible = !!pose;
    if (pose) hits.matrix.fromArray(pose.transform.matrix);
  }
  if (!renderer.xr.isPresenting) {
    controls.update();
    if (!dirty) return;
    dirty = false;
  }
  renderer.render(scene, camera);
});
