import {
  AnimationMixer, Box3, Clock, Color, DirectionalLight, HemisphereLight, PerspectiveCamera,
  Scene, Sphere, Vector3, WebGLRenderer, LoadingManager,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const viewports = Array.from(document.querySelectorAll(".model-viewport"));
const status = document.querySelector("#preview-status");
const reset = document.querySelector("#reset-view");

async function loadPane(viewport) {
  const canvas = viewport.querySelector("canvas");
  const renderer = new WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

  const scene = new Scene();
  scene.background = new Color("#253244");
  scene.add(new HemisphereLight(0xffffff, 0x546178, 2));
  const light = new DirectionalLight(0xffffff, 2.2);
  light.position.set(3, 6, 4);
  scene.add(light);

  const camera = new PerspectiveCamera(40, 1, 0.01, 100);
  const controls = new OrbitControls(camera, canvas);
  controls.enablePan = false;
  controls.enabled = false;

  function render() {
    renderer.render(scene, camera);
  }

  function resize() {
    const { clientWidth, clientHeight } = viewport;
    renderer.setSize(clientWidth, clientHeight, false);
    camera.aspect = clientWidth / Math.max(clientHeight, 1);
    camera.updateProjectionMatrix();
    render();
  }

  new ResizeObserver(resize).observe(viewport);
  resize();

  const modelUrl = new URL(viewport.dataset.model, window.location.href).href;
  const loading = new LoadingManager();
  loading.setURLModifier((value) => {
    const resolved = new URL(value, window.location.href);
    if (resolved.href === modelUrl || resolved.protocol === "blob:" || resolved.protocol === "data:") {
      return resolved.href;
    }
    throw new Error("The GLB references a resource outside the model.");
  });

  const { scene: model, animations } = await new GLTFLoader(loading).loadAsync(modelUrl);
  const sphere = new Box3().setFromObject(model).getBoundingSphere(new Sphere());
  if (!(sphere.radius > 0) || !Number.isFinite(sphere.radius)) {
    throw new Error("The model has no previewable geometry.");
  }
  scene.add(model);
  // The bounds above are the rest pose, so the view does not jump while an animation plays.
  const mixer = new AnimationMixer(model);

  return { camera, controls, sphere, render, mixer, animations };
}

async function showModels() {
  const panes = await Promise.all(viewports.map(loadPane));
  const radius = Math.max(...panes.map(({ sphere }) => sphere.radius));
  const direction = new Vector3(1, 0.65, 1).normalize();
  let synchronizing = false;

  function applyPose(offset, source) {
    synchronizing = true;
    try {
      for (const pane of panes) {
        if (pane !== source) {
          pane.camera.position.copy(pane.sphere.center).add(offset);
          pane.controls.update();
        }
        pane.render();
      }
    } finally {
      synchronizing = false;
    }
  }

  for (const pane of panes) {
    pane.controls.target.copy(pane.sphere.center);
    pane.controls.minDistance = radius * 0.3;
    pane.controls.addEventListener("change", () => {
      if (!synchronizing) {
        applyPose(pane.camera.position.clone().sub(pane.sphere.center), pane);
      }
    });
  }

  function resetView() {
    // Frame the larger model in the narrower pane and keep both at the same scale.
    const halfFov = Math.min(...panes.map(({ camera }) => {
      const vertical = camera.fov * Math.PI / 360;
      return Math.min(vertical, Math.atan(Math.tan(vertical) * camera.aspect));
    }));
    const distance = 1.15 * radius / Math.sin(halfFov);
    for (const { camera, controls } of panes) {
      camera.near = radius * 0.01;
      camera.far = distance + radius * 100;
      camera.updateProjectionMatrix();
      controls.maxDistance = distance * 8;
    }
    applyPose(direction.clone().multiplyScalar(distance));
  }

  resetView();
  for (const { controls } of panes) {
    controls.enabled = true;
  }
  reset.disabled = false;
  reset.addEventListener("click", resetView);
  showAnimations(panes);
  status.textContent = panes.length === 1
    ? "Drag to rotate. Scroll or pinch to zoom."
    : "Drag either model to rotate both. Scroll or pinch to zoom both.";
}

// A model with animations gets a picker beside Reset view. Each pane plays the chosen one, if it has it.
function showAnimations(panes) {
  const names = [...new Set(panes.flatMap(({ animations }) => animations.map((clip) => clip.name)))];
  if (!names.length) return;
  const label = document.createElement("label");
  label.className = "animation-choice";
  label.textContent = "Animation ";
  const choice = document.createElement("select");
  choice.id = "animation";
  choice.append(new Option("None (rest pose)", ""), ...names.map((name) => new Option(name, name)));
  label.append(choice);
  reset.before(label);

  const clock = new Clock();
  let frame = 0;
  function tick() {
    const delta = clock.getDelta();
    for (const pane of panes) {
      pane.mixer.update(delta);
      pane.render();
    }
    frame = requestAnimationFrame(tick);
  }
  function play() {
    cancelAnimationFrame(frame);
    for (const pane of panes) {
      pane.mixer.stopAllAction();
      const clip = pane.animations.find(({ name }) => name === choice.value);
      if (clip) pane.mixer.clipAction(clip).play();
      pane.mixer.update(0);
      pane.render();
    }
    if (choice.value) {
      clock.getDelta();
      tick();
    }
  }
  choice.addEventListener("change", play);
  // Start moving, unless the user asked for less motion; "idle" first when there is one.
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    choice.value = names.includes("idle") ? "idle" : names[0];
  }
  play();
}

showModels().catch((error) => {
  console.error(error);
  status.textContent = viewports.length === 1
    ? "Unable to display this model. Open the GLB in a local 3D viewer."
    : "Unable to display both models. Open the GLBs in a local 3D viewer.";
});
