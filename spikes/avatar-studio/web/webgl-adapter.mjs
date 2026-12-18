import {meshGuard, meshIdentity} from './mesh.mjs';

// Experimental WebGL2 consumer of the renderer-independent pose frame.
const vertexSource = `#version 300 es
layout(location = 0) in vec2 position;
layout(location = 1) in vec2 uv;
uniform vec3 xformX;
uniform vec3 xformY;
uniform vec2 canvasSize;
out vec2 texCoord;
void main() {
  vec3 p = vec3(position, 1.);
  vec2 target = vec2(dot(xformX, p), dot(xformY, p));
  gl_Position = vec4(target / canvasSize * vec2(2., -2.) + vec2(-1., 1.), 0., 1.);
  texCoord = uv;
}`;

const fragmentSource = `#version 300 es
precision highp float;
in vec2 texCoord;
uniform sampler2D partTexture;
uniform float opacity;
uniform sampler2D clipTexture;
uniform ivec4 clipBox;
uniform ivec2 clipOrigin;
uniform float canvasHeight;
uniform vec2 stageOffset;
out vec4 rgba;
void main() {
  float coverage = 1.;
  if (clipBox.z > 0) {
    vec2 pixel = vec2(gl_FragCoord.x, canvasHeight - gl_FragCoord.y) - stageOffset;
    ivec2 local = ivec2(floor(pixel)) - clipBox.xy;
    if (any(lessThan(local, ivec2(0))) || any(greaterThanEqual(local, clipBox.zw))) discard;
    coverage = texelFetch(clipTexture, clipOrigin + local, 0).r;
  }
  rgba = texture(partTexture, texCoord) * opacity * coverage;
}`;

const noClip = [0, 0, 0, 0, 0, 0];
const budget = 128 * 1024 * 1024;

function invariant(condition, message) {
  if (!condition) throw Error(message);
}

export class WebGLPoseRenderer {
  constructor(canvas, {maxTextureBytes = budget, clipAtlasSize = null, sharedCoverage = false, blendTransitions = new Map()} = {}) {
    const gl = canvas.getContext('webgl2', {alpha: true, premultipliedAlpha: true, antialias: false});
    invariant(gl, 'WebGL2 is unavailable');
    this.canvas = canvas;
    this.gl = gl;
    this.maxTextureBytes = maxTextureBytes;
    this.clipAtlasSize = clipAtlasSize;
    // Only for disjoint source texels on a welded mesh. At a cut, linear
    // filtering splits one coverage between textures. Source-over would
    // multiply the shared edge by its own partial transparency a second time.
    this.sharedCoverage = sharedCoverage;
    this.blendTransitions = blendTransitions;
    this.resources = new Map();
    this.layers = new Map();
    this.textures = new Map();
    this.report = {draws: 0, presents: 0, cacheHits: 0, readbacks: 0, textureBytes: 0};
    this.disposed = false;
  }

  own(kind) {
    const resource = this.gl['create' + kind]();
    invariant(resource, 'Unable to allocate ' + kind);
    this.resources.set(resource, kind);
    return resource;
  }

  initializeProgram() {
    const gl = this.gl;
    const shaders = [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]].map(([type, source]) => {
      const shader = gl.createShader(type);
      invariant(shader, 'Unable to allocate Shader');
      this.resources.set(shader, 'Shader');
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      invariant(gl.getShaderParameter(shader, gl.COMPILE_STATUS), gl.getShaderInfoLog(shader));
      return shader;
    });
    this.program = this.own('Program');
    for (const shader of shaders) gl.attachShader(this.program, shader);
    gl.linkProgram(this.program);
    invariant(gl.getProgramParameter(this.program, gl.LINK_STATUS), gl.getProgramInfoLog(this.program));
    for (const shader of shaders) {
      gl.detachShader(this.program, shader);
      gl.deleteShader(shader);
      this.resources.delete(shader);
    }
    gl.useProgram(this.program);
    this.uniforms = Object.fromEntries(['xformX', 'xformY', 'canvasSize', 'opacity', 'partTexture',
      'clipTexture', 'clipBox', 'clipOrigin', 'canvasHeight', 'stageOffset']
      .map(name => [name, gl.getUniformLocation(this.program, name)]));
    gl.uniform2f(this.uniforms.canvasSize, this.canvas.width, this.canvas.height);
    gl.uniform1f(this.uniforms.canvasHeight, this.canvas.height);
    gl.uniform1i(this.uniforms.clipTexture, 1);
  }

  allocateTexture(width, height, bitmap = null) {
    const gl = this.gl;
    const limit = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    invariant(width > 0 && height > 0 && width <= limit && height <= limit, 'Texture exceeds device limits');
    const bytes = width * height * 4;
    invariant(this.report.textureBytes + bytes <= this.maxTextureBytes, 'Texture budget exceeded');
    const texture = this.own('Texture');
    gl.bindTexture(gl.TEXTURE_2D, texture);
    for (const param of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, param, gl.CLAMP_TO_EDGE);
    for (const param of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, param, gl.LINEAR);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, width, height);
    if (bitmap) gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
    invariant(gl.getError() === gl.NO_ERROR, 'WebGL texture upload failed');
    this.report.textureBytes += bytes;
    return texture;
  }

  geometry(part) {
    const gl = this.gl;
    const [left, top, right, bottom] = part.bounds;
    const vertices = part.geometry.vertices.flatMap(([x, y]) => [x, y, (x - left) / (right - left), (y - top) / (bottom - top)]);
    const triangles = part.geometry.triangles.flat();
    const vao = this.own('VertexArray');
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.own('Buffer'));
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(vertices), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.own('Buffer'));
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(triangles), gl.STATIC_DRAW);
    for (let index = 0; index < 2; index++) {
      gl.enableVertexAttribArray(index);
      gl.vertexAttribPointer(index, 2, gl.FLOAT, false, 16, index * 8);
    }
    const layer = {vao, count: triangles.length};
    if (part.deformation) {
      layer.guard = meshGuard(part.geometry);
      layer.positions = this.own('Buffer');
      gl.bindBuffer(gl.ARRAY_BUFFER, layer.positions);
      gl.bufferData(gl.ARRAY_BUFFER, part.geometry.vertices.length * 8, gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 8, 0);
    }
    return layer;
  }

  async load(size, parts, getTexture, signal) {
    invariant(!this.disposed && !this.program, 'Create a fresh renderer for a different package');
    try {
      signal?.throwIfAborted();
      [this.canvas.width, this.canvas.height] = size;
      const gl = this.gl;
      this.initializeProgram();
      this.output = this.allocateTexture(...size);
      this.initializeClips();
      this.cache = this.own('Framebuffer');
      gl.bindFramebuffer(gl.FRAMEBUFFER, this.cache);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.output, 0);
      invariant(gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE, 'Incomplete frame cache');
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      for (const part of parts) {
        const input = getTexture(part);
        let texture = this.textures.get(input.key);
        if (!texture) {
          const response = await fetch(input.url, {signal});
          if (!response.ok) throw Error('Texture could not load: ' + part.id);
          const bitmap = await createImageBitmap(await response.blob(),
            {premultiplyAlpha: 'premultiply', colorSpaceConversion: 'none'});
          try {
            signal?.throwIfAborted();
            invariant(!this.disposed && !gl.isContextLost(), 'Renderer unavailable during upload');
            invariant(bitmap.width === part.bounds[2] - part.bounds[0] &&
                      bitmap.height === part.bounds[3] - part.bounds[1], 'Texture registration mismatch');
            const uploadStarted = performance.now();
            texture = this.allocateTexture(bitmap.width, bitmap.height, bitmap);
            this.report.layerTextureUploadMs = (this.report.layerTextureUploadMs ?? 0) +
              performance.now() - uploadStarted;
            this.report.layerTextureUploadBytes = (this.report.layerTextureUploadBytes ?? 0) +
              bitmap.width * bitmap.height * 4;
            this.textures.set(input.key, texture);
          } finally {
            bitmap.close();
          }
        }
        this.layers.set(part.id, {...this.geometry(part), texture, original: texture, bounds: part.bounds});
        if (part.deformation) this.dynamicLayers = true;
      }
      invariant(gl.getError() === gl.NO_ERROR, 'WebGL package upload failed');
    } catch (error) {
      this.dispose();
      throw error;
    }
  }

  // Swap a complete revision without touching geometry or shared source textures.
  // Callers own the decoded, premultiplied bitmaps.
  replaceLayers(bitmaps) {
    const gl = this.gl;
    invariant(this.program && !this.disposed && !gl.isContextLost(), 'Renderer unavailable');
    for (const [id, bitmap] of bitmaps) {
      const layer = this.layers.get(id);
      invariant(layer, 'Unknown part');
      const [x, y, r, b] = layer.bounds;
      invariant(bitmap.width === r-x && bitmap.height === b-y, 'Texture registration mismatch');
    }
    const fresh = new Map();
    const previous = new Set(this.resources.keys());
    const initialBytes = this.report.textureBytes;
    gl.activeTexture(gl.TEXTURE0);
    try {
      for (const [id, bitmap] of bitmaps)
        fresh.set(id, this.allocateTexture(bitmap.width, bitmap.height, bitmap));
    } catch (error) {
      for (const resource of this.resources.keys()) {
        if (!previous.has(resource)) {
          gl.deleteTexture(resource);
          this.resources.delete(resource);
        }
      }
      this.report.textureBytes = initialBytes;
      throw error;
    }
    for (const [id, layer] of this.layers) {
      if (layer.texture !== layer.original) {
        const [x, y, r, b] = layer.bounds;
        this.report.textureBytes -= (r-x)*(b-y)*4;
        gl.deleteTexture(layer.texture);
        this.resources.delete(layer.texture);
      }
      layer.texture = fresh.get(id) ?? layer.original;
    }
    this.frameKey = null;
  }

  initializeClips() {
    if (!this.clipAtlasSize) return;
    const gl = this.gl;
    const [width, height] = this.clipAtlasSize;
    const limit = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    invariant(this.clipAtlasSize.length === 2 && [width, height].every(n => Number.isInteger(n) && n > 0 && n <= limit),
      'Invalid clip atlas size');
    invariant(this.report.textureBytes + width * height <= this.maxTextureBytes, 'Clip atlas exceeds texture budget');
    this.clipTexture = this.own('Texture');
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, this.clipTexture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.R8, width, height);
    gl.activeTexture(gl.TEXTURE0);
    this.report.textureBytes += width * height;
  }

  uploadClips(regions) {
    const gl = this.gl;
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, this.clipTexture);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    for (const {x, y, width, height, data} of regions) {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, width, height, gl.RED, gl.UNSIGNED_BYTE, data);
    }
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.activeTexture(gl.TEXTURE0);
    invariant(gl.getError() === gl.NO_ERROR, 'Clip atlas upload failed');
  }

  draw(frame, {forcePresent = false, synchronize = false, clipAtlas = null, clipUpdates = null} = {}) {
    const gl = this.gl;
    invariant(!this.disposed && !gl.isContextLost(), 'Renderer is unavailable');
    const {width, height} = this.canvas;
    invariant(frame.canvas[0] === width && frame.canvas[1] === height && frame.parts.length === this.layers.size,
      'Pose does not match the loaded package geometry');
    const [rootX, rootY] = frame.rootOffset ?? [0, 0];
    invariant(Number.isFinite(rootX) && Number.isFinite(rootY), 'Invalid root offset');
    const [clipWidth, clipHeight] = this.clipAtlasSize ?? [0, 0];
    invariant(clipAtlas === null || (this.clipTexture && clipAtlas instanceof Uint8Array &&
      clipAtlas.length === clipWidth * clipHeight), 'Invalid clip atlas pixels');
    invariant(clipUpdates === null || (this.clipTexture && clipAtlas === null && Array.isArray(clipUpdates) &&
      clipUpdates.every(({x, y, width: w, height: h, data}) =>
        [x, y, w, h].every(Number.isSafeInteger) && x >= 0 && y >= 0 && w > 0 && h > 0 &&
        x + w <= clipWidth && y + h <= clipHeight && data instanceof Uint8Array && data.length === w * h)),
    'Invalid clip update');
    const uploads = clipAtlas === null ? clipUpdates : [{
      x: 0, y: 0, width: clipWidth, height: clipHeight, data: clipAtlas,
    }];
    const layerOrder = this.layers.keys();
    const meshes = this.dynamicLayers ? new Map() : null;
    for (const {id, matrix, opacity, vertices, clip} of frame.parts) {
      invariant(layerOrder.next().value === id && matrix.length === 6 &&
        matrix.every(value => Number.isFinite(value) && Math.abs(value) <= 1e7) &&
        Number.isFinite(opacity) && opacity >= 0 && opacity <= 1, 'Invalid pose target');
      const [a, b, , c, d] = matrix;
      invariant(a * d - b * c >= 1e-4 * Math.hypot(a, b, c, d) && a * d > b * c, 'Folded pose target');
      if (clip) {
        const [, , w, h, x, y] = clip;
        invariant(uploads && clip.length === 6 && clip.every(Number.isSafeInteger) &&
          w > 0 && h > 0 && x >= 0 && y >= 0 && x + w <= clipWidth && y + h <= clipHeight, 'Invalid clip region');
      }
      const layer = meshes && this.layers.get(id);
      if (layer?.guard && opacity) {
        const coordinates = layer.guard(vertices, id).flat();
        meshes.set(id, {coordinates, key: coordinates.join(',')});
      }
    }
    const partsKey = frame.parts.map(p => p.opacity === 0 ? p.id :
      [p.id, p.opacity, p.clip?.join(',') ?? '', meshes?.get(p.id)?.key ?? p.matrix.join(',')].join(',')).join('|');
    const key = rootX || rootY ? rootX + ',' + rootY + '|' + partsKey : partsKey;
    if (!uploads?.length && this.frameKey === key) {
      this.report.cacheHits++;
      if (forcePresent) this.present();
    } else {
      const started = performance.now();
      const previousUploadsMs = (this.report.clipUploadMs ?? 0) + (this.report.meshUploadMs ?? 0);
      gl.bindFramebuffer(gl.FRAMEBUFFER, this.cache);
      gl.viewport(0, 0, width, height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(this.program);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, this.sharedCoverage ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
      gl.activeTexture(gl.TEXTURE0);
      gl.uniform1i(this.uniforms.partTexture, 0);
      gl.uniform2f(this.uniforms.stageOffset, rootX, rootY);
      if (uploads?.length) {
        const uploadStart = performance.now();
        this.uploadClips(uploads);
        this.report.clipUploadMs = (this.report.clipUploadMs ?? 0) + performance.now() - uploadStart;
        this.report.clipUploadBytes = (this.report.clipUploadBytes ?? 0) +
          uploads.reduce((total, region) => total + region.data.length, 0);
        this.report.clipUploads = (this.report.clipUploads ?? 0) + uploads.length;
      }
      for (const {id, matrix, opacity, clip} of frame.parts) {
        // A backing layer may sit behind previously drawn pixels. Transitions
        // also apply when that layer happens to be hidden in the current pose.
        const blend = this.blendTransitions.get(id);
        if (blend === 'behind') gl.blendFunc(gl.ONE_MINUS_DST_ALPHA, gl.ONE);
        if (blend === 'over') gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        if (!opacity) continue;
        const part = this.layers.get(id);
        const mesh = meshes?.get(id);
        const [a, b, x, c, d, y] = mesh ? meshIdentity : matrix;
        if (mesh && mesh.key !== part.positionKey) {
          const start = performance.now();
          gl.bindBuffer(gl.ARRAY_BUFFER, part.positions);
          const positions = new Float32Array(mesh.coordinates);
          gl.bufferSubData(gl.ARRAY_BUFFER, 0, positions);
          part.positionKey = mesh.key;
          this.report.meshUploads = (this.report.meshUploads ?? 0) + 1;
          this.report.meshUploadBytes = (this.report.meshUploadBytes ?? 0) + positions.byteLength;
          this.report.meshUploadMs = (this.report.meshUploadMs ?? 0) + performance.now() - start;
        }
        gl.uniform3f(this.uniforms.xformX, a, b, x + rootX);
        gl.uniform3f(this.uniforms.xformY, c, d, y + rootY);
        gl.uniform1f(this.uniforms.opacity, opacity);
        const [left, top, w, h, atlasX, atlasY] = clip ?? noClip;
        gl.uniform4i(this.uniforms.clipBox, left, top, w, h);
        gl.uniform2i(this.uniforms.clipOrigin, atlasX, atlasY);
        gl.bindVertexArray(part.vao);
        gl.bindTexture(gl.TEXTURE_2D, part.texture);
        gl.drawElements(gl.TRIANGLES, part.count, gl.UNSIGNED_SHORT, 0);
      }
      gl.bindVertexArray(null);
      this.frameKey = key;
      this.report.draws++;
      this.present();
      const drawMs = performance.now() - started;
      const uploadMs = (this.report.clipUploadMs ?? 0) + (this.report.meshUploadMs ?? 0) - previousUploadsMs;
      this.report.drawSubmitMs = (this.report.drawSubmitMs ?? 0) + drawMs;
      this.report.drawCommandsMs = (this.report.drawCommandsMs ?? 0) + Math.max(0, drawMs - uploadMs);
    }
    if (synchronize) return this.read();
    return null;
  }

  present() {
    const gl = this.gl;
    const {width, height} = this.canvas;
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, this.cache);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
    gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, null);
    this.report.presents++;
  }

  read() {
    const gl = this.gl;
    const {width, height} = this.canvas;
    const pixels = this.readBuffer ??= new Uint8Array(width * height * 4);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, this.cache);
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, null);
    invariant(gl.getError() === gl.NO_ERROR, 'WebGL readback failed');
    this.report.readbacks++;
    return pixels;
  }

  ownership() {
    const counts = {};
    for (const kind of this.resources.values()) counts[kind] = (counts[kind] ?? 0) + 1;
    return {...counts, textureBytes: this.report.textureBytes, cachedFrames: Number(Boolean(this.frameKey)), atlases: 0};
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    const gl = this.gl;
    gl.useProgram(null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.bindVertexArray(null);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, null);
    if (this.clipTexture) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, null);
      gl.activeTexture(gl.TEXTURE0);
    }
    gl.bindTexture(gl.TEXTURE_2D, null);
    for (const [resource, kind] of this.resources) gl['delete' + kind](resource);
    this.program = this.output = this.cache = this.clipTexture = null;
    this.resources.clear();
    this.textures.clear();
    this.layers.clear();
    this.readBuffer = null;
    this.frameKey = null;
    this.report.textureBytes = 0;
  }
}
