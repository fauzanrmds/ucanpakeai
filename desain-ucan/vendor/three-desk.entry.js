// Sumber buat vendor/three-desk.min.js: cuma bagian three.js yang dipakai hero-3d-scene.js.
// Kalau nambah class baru di scene, tambahin di sini lalu build ulang (three@0.187.0):
//   npm i three@0.187.0 esbuild
//   npx esbuild vendor/three-desk.entry.js --bundle --format=esm --minify --legal-comments=none --outfile=vendor/three-desk.min.js
export {
  BoxGeometry, CanvasTexture, CircleGeometry, Color, CylinderGeometry, DirectionalLight, EdgesGeometry, Fog,
  GridHelper, Group, HemisphereLight, LineBasicMaterial, LineSegments, MathUtils, Mesh, MeshBasicMaterial,
  MeshLambertMaterial, PCFShadowMap, PerspectiveCamera, PlaneGeometry, SRGBColorSpace, Scene, ShadowMaterial,
  TorusGeometry, Vector3, WebGLRenderer,
} from "three";
