// SPDX-License-Identifier: AGPL-3.0-only
// Research harness for the separately licensed fixed LangCore adapter.
(() => {
  const canvas = document.querySelector('canvas');
  const gl = spike.gl();
  const width = 1086;
  const height = 1448;
  const viewportGetters = {
    width: Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, 'width').get,
    height: Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, 'height').get,
  };
  const onePixel = new Uint8Array(4);
  let virtual = false;
  let active;
  for (const dimension of ['width', 'height']) {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, dimension);
    Object.defineProperty(canvas, dimension, {
      configurable: true,
      get() { return virtual ? (dimension === 'width' ? width : height) : descriptor.get.call(canvas); },
      set(value) { descriptor.set.call(canvas, value); },
    });
  }
  for (const dimension of ['Width', 'Height']) {
    const key = 'client' + dimension;
    const {get} = Object.getOwnPropertyDescriptor(Element.prototype, key);
    Object.defineProperty(canvas, key, {
      configurable: true,
      get() { return virtual ? (dimension === 'Width' ? width : height) : get.call(canvas); },
    });
  }

  function createFilter(context) {
    const program = context.createProgram();
    function attach(type, source) {
      const shader = context.createShader(type);
      context.shaderSource(shader, source);
      context.compileShader(shader);
      if (!context.getShaderParameter(shader, context.COMPILE_STATUS)) throw Error(context.getShaderInfoLog(shader));
      context.attachShader(program, shader);
      context.deleteShader(shader);
    }
    attach(context.VERTEX_SHADER, `#version 300 es
      uniform float zoom;
      uniform bool flip;
      out vec2 uv;
      const vec2 vertices[4] = vec2[4](vec2(-1.,-1.),vec2(1.,-1.),vec2(-1.,1.),vec2(1.,1.));
      void main() {
        vec2 p = vertices[gl_VertexID];
        uv = vec2((p.x+1.)*.5, ((flip ? -p.y : p.y)+1.)*.5);
        gl_Position = vec4(p*zoom,0.,1.);
      }`);
    attach(context.FRAGMENT_SHADER, `#version 300 es
      precision highp float;
      in vec2 uv;
      uniform sampler2D colorImage;
      out vec4 color;
      void main() { color = texture(colorImage, uv); }`);
    context.linkProgram(program);
    if (!context.getProgramParameter(program, context.LINK_STATUS)) throw Error(context.getProgramInfoLog(program));
    const texture = context.createTexture();
    const vao = context.createVertexArray();
    const zoom = context.getUniformLocation(program, 'zoom');
    const flip = context.getUniformLocation(program, 'flip');
    context.bindTexture(context.TEXTURE_2D, texture);
    context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MIN_FILTER, context.LINEAR_MIPMAP_LINEAR);
    context.texParameteri(context.TEXTURE_2D, context.TEXTURE_MAG_FILTER, context.LINEAR);
    context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_S, context.CLAMP_TO_EDGE);
    context.texParameteri(context.TEXTURE_2D, context.TEXTURE_WRAP_T, context.CLAMP_TO_EDGE);
    return {
      texture,
      draw(w, h, scale, flipped) {
        context.useProgram(program);
        context.bindVertexArray(vao);
        context.viewport(0, 0, w, h);
        context.clearColor(0, 0, 0, 0);
        context.clear(context.COLOR_BUFFER_BIT);
        context.uniform1f(zoom, scale);
        context.uniform1i(flip, flipped ? 1 : 0);
        context.drawArrays(context.TRIANGLE_STRIP, 0, 4);
      },
      delete() {
        context.deleteTexture(texture);
        context.deleteProgram(program);
        context.deleteVertexArray(vao);
      },
    };
  }

  function dual(w, h, reuse, counters) {
    const out = document.createElement('canvas');
    const context = out.getContext('webgl2', {premultipliedAlpha:true, preserveDrawingBuffer:true, antialias:true});
    const filter = createFilter(context);
    function resize() {
      out.width = w;
      out.height = h;
      counters.outputWidthAndHeightAssignments += 2;
    }
    if (reuse) {
      resize();
      context.texImage2D(context.TEXTURE_2D, 0, context.RGBA, width, height, 0,
                         context.RGBA, context.UNSIGNED_BYTE, null);
      counters.textureStorageAllocations++;
    }
    spike.size(width, height);
    spike.camera(1);
    return {
      gl: context,
      canvas: out,
      render(values, dt, bind) { spike.draw(values, dt, bind ? 'bind' : 'pose'); },
      scale(source) {
        if (!reuse) resize();
        context.bindTexture(context.TEXTURE_2D, filter.texture);
        context.pixelStorei(context.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
        if (reuse) {
          context.texSubImage2D(context.TEXTURE_2D, 0, 0, 0, context.RGBA, context.UNSIGNED_BYTE, source);
        } else {
          context.texImage2D(context.TEXTURE_2D, 0, context.RGBA, context.RGBA, context.UNSIGNED_BYTE, source);
          counters.textureStorageAllocations++;
        }
        counters.uploads++;
        context.generateMipmap(context.TEXTURE_2D);
        counters.mipmaps++;
        filter.draw(w, h, .975, true);
      },
      stop() {
        filter.delete();
        context.getExtension('WEBGL_lose_context').loseContext();
      },
    };
  }

  function single(w, h, counters) {
    spike.size(w, h);
    spike.camera(1);
    canvas.width = w;
    canvas.height = h;
    counters.outputWidthAndHeightAssignments += 2;
    const previousTexture = gl.getParameter(gl.TEXTURE_BINDING_2D);
    const filter = createFilter(gl);
    gl.texStorage2D(gl.TEXTURE_2D, Math.floor(Math.log2(Math.max(width, height))) + 1, gl.RGBA8, width, height);
    counters.textureStorageAllocations++;
    const resolved = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, resolved);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, filter.texture, 0);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw Error('incomplete resolve target');
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    const samples = Math.min(gl.getParameter(gl.SAMPLES), gl.getParameter(gl.MAX_SAMPLES));
    counters.samples = samples;
    const target = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, target);
    function attachment(format, point) {
      const buffer = gl.createRenderbuffer();
      gl.bindRenderbuffer(gl.RENDERBUFFER, buffer);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, width, height);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, point, gl.RENDERBUFFER, buffer);
      return buffer;
    }
    const color = attachment(gl.RGBA8, gl.COLOR_ATTACHMENT0);
    const stencil = attachment(gl.DEPTH24_STENCIL8, gl.DEPTH_STENCIL_ATTACHMENT);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw Error('incomplete multisample target');
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.bindRenderbuffer(gl.RENDERBUFFER, null);
    gl.bindTexture(gl.TEXTURE_2D, previousTexture);
    return {
      gl,
      canvas,
      render(values, dt, bind) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, target);
        virtual = true;
        try {
          spike.draw(values, dt, bind ? 'bind' : 'pose');
        } finally {
          virtual = false;
        }
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, resolved);
        gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
        counters.resolves++;
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      },
      scale() {
        const program = gl.getParameter(gl.CURRENT_PROGRAM);
        const vao = gl.getParameter(gl.VERTEX_ARRAY_BINDING);
        const tex = gl.getParameter(gl.TEXTURE_BINDING_2D);
        const blend = gl.isEnabled(gl.BLEND);
        gl.disable(gl.BLEND);
        gl.bindTexture(gl.TEXTURE_2D, filter.texture);
        gl.generateMipmap(gl.TEXTURE_2D);
        counters.mipmaps++;
        filter.draw(w, h, .975, false);
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.bindVertexArray(vao);
        gl.useProgram(program);
        if (blend) gl.enable(gl.BLEND);
      },
      stop() {
        filter.delete();
        gl.deleteFramebuffer(target);
        gl.deleteFramebuffer(resolved);
        gl.deleteRenderbuffer(color);
        gl.deleteRenderbuffer(stencil);
      },
    };
  }
  window.filterProbe = {
    setup(mode, w, h) {
      active?.stop();
      const counts = {contexts:mode === 'single' ? 1 : 2, outputWidthAndHeightAssignments:0,
                      uploads:0, mipmaps:0, textureStorageAllocations:0, resolves:0};
      const target = mode === 'single' ? single(w, h, counts) : dual(w, h, mode === 'reuse', counts);
      active = {
        stop: target.stop, counts,
        frame(values, dt, bind, capture, synchronize = true) {
          const start = performance.now();
          target.render(values, dt, bind);
          target.scale(canvas);
          if (synchronize || capture) {
            target.gl.readPixels(0, 0, 1, 1, target.gl.RGBA, target.gl.UNSIGNED_BYTE, onePixel);
            const error = target.gl.getError() || gl.getError();
            if (error) throw Error('WebGL error ' + error);
          }
          if (capture) return target.canvas.toDataURL();
          return performance.now() - start;
        },
        reference(image) {
          target.scale(image);
          return target.canvas.toDataURL();
        },
      };
    },
    frame(...args) { return active.frame(...args); },
    async reference(data) {
      const img = new Image();
      img.src = data;
      await img.decode();
      return active.reference(img);
    },
    counts() { return {...active.counts, canvas: [
      viewportGetters.width.call(canvas), viewportGetters.height.call(canvas)]}; },
    stop() { active?.stop(); active = undefined; },
  };
})();
