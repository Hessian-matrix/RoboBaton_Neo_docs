import * as THREE from '../three.module.js';
import { GLTFLoader } from '../GLTFLoader.js';
import { mergeGeometries } from '../BufferGeometryUtils.js';

// Check the expected release before DecompressionStream verifies the payload CRC.
function download(progress, data) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('GET', `scene.bin?crc=${data.crc}`);
    request.responseType = 'arraybuffer';
    request.timeout = 120000;
    request.onprogress = event => progress(Math.min(1, event.loaded / data.bytes));
    request.onerror = request.ontimeout = () => reject(new Error('Scene transfer interrupted'));
    request.onload = () => {
      if (request.status !== 200 || request.response?.byteLength !== data.bytes) {
        reject(new Error(`Incomplete scene (HTTP ${request.status})`));
        return;
      }
      const trailer = new DataView(request.response, data.bytes - 8);
      if (trailer.getUint32(0, true) !== data.crc || trailer.getUint32(4, true) !== data.length) {
        reject(new Error('Unexpected scene version'));
        return;
      }
      resolve(request.response);
    };
    request.send();
  });
}

// Inverse of tools/pack_lab.py. All views start on a four-byte boundary.
// Expand repeated views into independent storage: batch() transforms meshes in place.
function restoreModel(packed) {
  const header = new DataView(packed);
  if (header.getUint32(0, true) !== 0x31424c4e) throw new Error('Unknown lab format'); // NLB1
  const size = header.getUint32(4, true);
  let dst = header.getUint32(8, true);
  if (dst < 28 || dst > size || size !== header.getUint32(20, true)) throw new Error('Invalid GLB size');
  const model = new Uint8Array(size);
  model.set(new Uint8Array(packed, 12, dst));
  let src = 12 + dst;
  while (src < packed.byteLength) {
    const kind = header.getUint32(src, true);
    const bytes = header.getUint32(src + 4, true);
    src += 8;
    if (kind === 0) {
      const start = header.getUint32(src, true);
      if (start + bytes > dst) throw new Error('Invalid mesh reference');
      model.copyWithin(dst, start, start + bytes);
      src += 4;
    } else {
      if (kind > 4) throw new Error('Unknown mesh block');
      const Type = kind === 1 ? Uint16Array : kind === 4 ? Uint8Array : Uint32Array;
      const lanes = kind === 1 ? 3 : kind;
      const length = bytes / Type.BYTES_PER_ELEMENT;
      const input = new Type(packed, src, length);
      const output = new Type(model.buffer, dst, length);
      let j = 0;
      for (let lane = 0; lane < lanes; lane++) {
        let previous = 0;
        for (let i = lane; i < length; i += lanes) {
          output[i] = kind === 1 ? (previous += input[j++]) : input[j++];
        }
      }
      if (kind === 4) {
        for (let i = 0; i < length; i += 4) {
          output[i] += output[i + 1];
          output[i + 2] += output[i + 1];
        }
      }
      src += (bytes + 3) & ~3;
    }
    dst += (bytes + 3) & ~3;
  }
  if (src !== packed.byteLength || dst !== size) throw new Error('Incomplete GLB');
  return model.buffer;
}

async function inflate(buffer, length) {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(buffer));
      controller.close();
    },
  });
  const reader = stream.pipeThrough(new DecompressionStream('gzip')).getReader();
  const packed = new Uint8Array(length);
  let offset = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    packed.set(value, offset);
    offset += value.byteLength;
  }
  if (offset !== length) throw new Error('Incomplete scene');
  return restoreModel(packed.buffer);
}

// This scene contains only embedded JPEGs with default samplers. Decode the
// buffer views directly: no blob URLs, network subrequests or CORS dependency.
function embeddedTextures(parser) {
  return {
    name: 'LabTextures',
    async loadTexture(index) {
      const image = parser.json.images[parser.json.textures[index].source];
      const bytes = await parser.getDependency('bufferView', image.bufferView);
      const bitmap = await createImageBitmap(new Blob([bytes], { type: image.mimeType }), {
        colorSpaceConversion: 'none',
      });
      const texture = new THREE.Texture(bitmap);
      texture.flipY = false;
      texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
      texture.needsUpdate = true;
      return texture;
    },
  };
}

function batch(model, renderer) {
  const opaque = new Map();
  const room = new THREE.Group();
  const roof = new THREE.Group();
  room.add(roof);
  const anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  model.updateMatrixWorld(true);
  for (const layer of model.children) {
    const parent = layer.name.startsWith('04') ? roof : room;
    layer.traverse(object => {
      if (!object.isMesh) return;
      const { geometry, material } = object;
      geometry.applyMatrix4(object.matrixWorld);
      if (material.map) material.map.anisotropy = anisotropy;
      material.envMapIntensity = .54;
      // Keep glass panes individually sortable and use their actual centres.
      if (material.transparent) {
        material.depthWrite = false;
        material.forceSinglePass = true;
        geometry.computeBoundingSphere();
        const centre = geometry.boundingSphere.center.clone();
        geometry.translate(-centre.x, -centre.y, -centre.z);
        const pane = new THREE.Mesh(geometry, material);
        pane.position.copy(centre);
        parent.add(pane);
        return;
      }
      const key = `${parent.id}:${material.id}`;
      if (!opaque.has(key)) opaque.set(key, { parent, material, parts: [] });
      opaque.get(key).parts.push(geometry);
    });
  }
  for (const { parent, material, parts } of opaque.values()) {
    const geometry = parts.length === 1 ? parts[0] : mergeGeometries(parts);
    if (parts.length > 1) parts.forEach(part => part.dispose());
    const mesh = new THREE.Mesh(geometry, material);
    mesh.matrixAutoUpdate = false;
    mesh.castShadow = parent !== roof && !material.emissiveMap && material.emissiveIntensity <= 1;
    mesh.receiveShadow = !material.emissiveMap;
    parent.add(mesh);
  }
  return { room, roof };
}

export async function loadRoom(renderer, data, onProgress, onDecode) {
  const archive = await download(onProgress, data);
  onDecode();
  const loader = new GLTFLoader().register(embeddedTextures);
  const gltf = await loader.parseAsync(await inflate(archive, data.length), '');
  return batch(gltf.scene, renderer);
}

// Broad luminous surfaces keep the metal and glass readable from any angle.
function reflectionMap(renderer) {
  const studio = new THREE.Scene();
  studio.background = new THREE.Color(.52, .55, .57);
  const panel = new THREE.PlaneGeometry(1, 1);
  const lights = new THREE.MeshBasicMaterial({ color: new THREE.Color(5, 5, 5) });
  for (const [x, y, z, w, h] of [[0, 9, 0, 12, 10], [2, 2, -8, 13, 4], [-8, 2, 2, 5, 7]]) {
    const mesh = new THREE.Mesh(panel, lights);
    mesh.position.set(x, y, z);
    mesh.lookAt(0, 0, 0);
    mesh.scale.set(w, h, 1);
    studio.add(mesh);
  }
  const generator = new THREE.PMREMGenerator(renderer);
  const target = generator.fromScene(studio, .032);
  generator.dispose();
  panel.dispose();
  lights.dispose();
  return target.texture;
}

export function lightRoom(scene, renderer) {
  scene.environment = reflectionMap(renderer);
  scene.add(new THREE.HemisphereLight(0xe7f5ff, 0xc1a487, 1.12));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  const key = new THREE.DirectionalLight(0xfff5e6, 1.61);
  key.position.set(4, 16, -7);
  key.castShadow = true;
  const shadow = key.shadow;
  const size = Math.min(renderer.capabilities.maxTextureSize, innerWidth < 700 ? 1536 : 3072);
  shadow.mapSize.set(size, size);
  shadow.radius = 4;
  shadow.bias = -.00018;
  shadow.normalBias = .009;
  Object.assign(shadow.camera, {left:-9.5, right:9.5, bottom:-9.5, top:9.5, near:1, far:36});
  shadow.camera.updateProjectionMatrix();
  scene.add(key);
  for (const [x,y,z,color,power] of [[-4,3,1,0xc8e5ff,.63], [0,2,5,0xffe4d0,.40]]) {
    const fill = new THREE.DirectionalLight(color, power);
    fill.position.set(x,y,z);
    scene.add(fill);
  }
}
