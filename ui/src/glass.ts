import type { Backdrop } from "./backdrop";

/* Smoked liquid glass, for real: the desktop behind the window is bent through the
 * rim of every [data-glass] element, softened in the middle, and the shapes
 * flow into each other when they come close. One canvas sits under the page. */

const MAX = 6;
const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }`;
const FRAG = `#version 300 es
precision highp float;
uniform sampler2D screen;
uniform vec2 view, origin, desk, light;
uniform vec4 box[${MAX}];
uniform vec2 shape[${MAX}];   // radius, presence 0..1
uniform int count;
uniform float ratio, solid;
out vec4 color;

float rounded(vec2 p, vec4 b, float r){
  vec2 h = b.zw * .5, q = abs(p - b.xy - h) - h + r;
  return length(max(q, 0.)) + min(max(q.x, q.y), 0.) - r;
}
float merge(float a, float b, float k){
  float h = max(k - abs(a - b), 0.) / k;
  return min(a, b) - h * h * k * .25;
}
float field(vec2 p){
  float d = 1e4;
  for (int i = 0; i < count; i++) d = merge(d, rounded(p, box[i], shape[i].x), 13.);
  return d;
}
float presence(vec2 p){
  float near = 1e4, v = 1.;
  for (int i = 0; i < count; i++){ float d = rounded(p, box[i], shape[i].x); if (d < near){ near = d; v = shape[i].y; } }
  return v;
}
vec3 behind(vec2 p, float soft){
  vec2 uv = (p + origin) / desk;
  vec2 s = vec2(soft) / desk;
  float lod = log2(max(soft, 1.));
  vec3 c = textureLod(screen, uv, lod).rgb * .28;
  c += textureLod(screen, uv + s * vec2( 1., .35), lod).rgb * .18;
  c += textureLod(screen, uv + s * vec2(-1.,-.35), lod).rgb * .18;
  c += textureLod(screen, uv + s * vec2(-.35, 1.), lod).rgb * .18;
  c += textureLod(screen, uv + s * vec2( .35,-1.), lod).rgb * .18;
  return c;
}
void main(){
  vec2 p = vec2(gl_FragCoord.x, view.y * ratio - gl_FragCoord.y) / ratio;
  float d = field(p), here = presence(p);
  // A shadow below the glass, deeper where the glass is present.
  float drop = field(p - vec2(0., 10.));
  float shade = .30 * here * exp(-max(drop, 0.) / 12.) * (1. - smoothstep(4., 19., d)) * smoothstep(-1., 1., d);
  if (d > 1.){ color = vec4(0., 0., 0., shade); return; }

  vec2 e = vec2(1., 0.);
  vec2 n = normalize(vec2(field(p + e.xy) - field(p - e.xy), field(p + e.yx) - field(p - e.yx)) + 1e-5);
  // The rim is a quarter-round bevel; light entering it bends outwards.
  float rim = clamp(-d / 22., 0., 1.);
  float slope = pow(1. - rim, 2.4);
  vec2 bend = n * slope * 34. * here;
  float soft = mix(2., 13., smoothstep(0., .9, rim)) * mix(.35, 1., here);
  vec3 c = vec3(behind(p + bend * 1.07, soft).r, behind(p + bend, soft).g, behind(p + bend * .93, soft).b);

  // Smoked glass passes about a quarter of the light, more through the thin rim.
  float grey = dot(c, vec3(.299, .587, .114));
  c = mix(vec3(grey), c, 1.35);
  c = c * mix(.25, .46, slope) + vec3(.040, .046, .050);
  c = mix(c, vec3(.085, .094, .100), solid * .97);

  // Two highlights on opposite sides of the rim, turning with the pointer.
  float lit = dot(n, normalize(light));
  float edge = smoothstep(-2.2, -.6, d) * (1. - smoothstep(-.6, .6, d));
  float glint = pow(max(lit, 0.), 2.5) + .55 * pow(max(-lit, 0.), 3.5);
  c += edge * (.13 + .72 * glint) * mix(.4, 1., here);
  c += slope * .10 * max(lit, 0.);
  c -= slope * .07 * max(-lit, 0.);

  float a = (1. - smoothstep(-.7, .7, d)) * smoothstep(0., .5, here);
  color = vec4(clamp(c, 0., 1.) * a, a + shade * (1. - a));
}`;

export class Glass {
  private gl: WebGL2RenderingContext | null;
  private at: Record<string, WebGLUniformLocation | null> = {};
  private loop = 0;
  private light = { x: -0.5, y: -1, gx: -0.5, gy: -1 };
  private seen = "";
  solid = false;

  constructor(
    private canvas: HTMLCanvasElement,
    private backdrop: Backdrop,
  ) {
    this.gl = canvas.getContext("webgl2", { premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: true, powerPreference: "low-power" });
    if (this.gl) this.setup(this.gl);
    addEventListener("pointermove", this.follow);
  }

  private follow = (e: PointerEvent) => {
    const x = e.clientX / innerWidth - 0.5;
    this.light.gx = -0.5 + x * 1.2;
    this.light.gy = -1;
  };

  private setup(gl: WebGL2RenderingContext) {
    const program = gl.createProgram();
    for (const [type, text] of [
      [gl.VERTEX_SHADER, VERT],
      [gl.FRAGMENT_SHADER, FRAG],
    ] as const) {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, text);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? "shader");
      gl.attachShader(program, s);
    }
    gl.linkProgram(program);
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.bindAttribLocation(program, 0, "p");
    gl.vertexAttribPointer(gl.getAttribLocation(program, "p"), 2, gl.FLOAT, false, 0, 0);
    for (const n of ["view", "origin", "desk", "light", "box", "shape", "count", "ratio", "solid"])
      this.at[n] = gl.getUniformLocation(program, n);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([60, 66, 70, 255]));
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.generateMipmap(gl.TEXTURE_2D);
  }

  start() {
    cancelAnimationFrame(this.loop);
    this.seen = "";
    const frame = () => {
      this.draw();
      this.loop = requestAnimationFrame(frame);
    };
    frame();
  }

  stop() {
    cancelAnimationFrame(this.loop);
  }

  dispose() {
    this.stop();
    removeEventListener("pointermove", this.follow);
  }

  private draw() {
    const gl = this.gl;
    if (!gl) return;
    const ratio = devicePixelRatio;
    const w = Math.round(innerWidth * ratio);
    const h = Math.round(innerHeight * ratio);
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
    const b = this.backdrop;
    const fresh = b.ready && b.fresh;
    if (b.ready && b.fresh && b.video.videoWidth) {
      b.fresh = false;
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, b.video);
      gl.generateMipmap(gl.TEXTURE_2D);
    }
    const boxes = new Float32Array(MAX * 4);
    const forms = new Float32Array(MAX * 2);
    const rects: DOMRect[] = [];
    for (const el of document.querySelectorAll<HTMLElement>("[data-glass]")) {
      if (rects.length === MAX) break;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      const i = rects.push(r) - 1;
      boxes.set([r.x, r.y, r.width, r.height], i * 4);
      forms.set([Math.min(Number(el.dataset.glass), r.height / 2, r.width / 2), Number(getComputedStyle(el).opacity)], i * 2);
    }
    this.light.x += (this.light.gx - this.light.x) * 0.08;
    this.light.y += (this.light.gy - this.light.y) * 0.08;
    // Still glass costs nothing: paint only when the desktop, a shape or the light moved.
    const seen = `${w},${h},${screenX},${screenY},${this.solid},${b.ready},${this.light.x.toFixed(2)},${rects.length},${boxes.join()},${forms.join()}`;
    if (!fresh && seen === this.seen) return;
    this.seen = seen;
    gl.viewport(0, 0, w, h);
    gl.uniform2f(this.at.view, w / ratio, h / ratio);
    gl.uniform2f(this.at.origin, screenX - b.bounds.x, screenY - b.bounds.y);
    gl.uniform2f(this.at.desk, b.bounds.width, b.bounds.height);
    gl.uniform2f(this.at.light, this.light.x, this.light.y);
    gl.uniform4fv(this.at.box, boxes);
    gl.uniform2fv(this.at.shape, forms);
    gl.uniform1i(this.at.count, rects.length);
    gl.uniform1f(this.at.ratio, ratio);
    gl.uniform1f(this.at.solid, this.solid || !b.ready ? 1 : 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
