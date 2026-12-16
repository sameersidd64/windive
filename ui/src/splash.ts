/* The dive-in: a drop of water falls down the screen, hits the desktop where the
 * panel will surface, and the real desktop ripples like water. Only the moving
 * water is painted, so everything else on screen stays live. */

const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }`;
const FRAG = `#version 300 es
precision highp float;
uniform sampler2D screen;
uniform vec2 view, hit;
uniform float t, drop;
out vec4 color;

float wave(float r, float at, float power){
  if (t < at) return 0.;
  float age = t - at, front = age * 1150.;
  float body = exp(-pow((r - front) / 90., 2.)) + .55 * exp(-pow((r - front + 170.) / 70., 2.));
  return power * body * exp(-age * 2.3) * sin((r - front) * .045);
}
void main(){
  vec2 p = vec2(gl_FragCoord.x, view.y - gl_FragCoord.y);
  vec2 away = p - hit;
  float r = length(away);
  vec2 dir = away / max(r, 1.);
  float h = wave(r, drop, 1.) + wave(r, drop + .14, .6) + wave(r, drop + .30, .35);
  float slope = h * 46.;
  vec3 c = vec3(
    texture(screen, (p - dir * slope * 1.06) / view).r,
    texture(screen, (p - dir * slope) / view).g,
    texture(screen, (p - dir * slope * .94) / view).b);
  c += clamp(h * dot(dir, normalize(vec2(-.5, -1.))), -.2, 1.) * .55;
  float a = smoothstep(.012, .07, abs(h));

  // The drop, stretched by its fall.
  if (t < drop){
    float fall = pow(t / drop, 2.1);
    vec2 at = vec2(hit.x, mix(-60., hit.y, fall));
    vec2 q = (p - at) / vec2(17. - 4. * fall, 17. + 34. * fall);
    if (q.y < 0.) q.x *= 1. + 1.7 * abs(q.y);
    float d = length(q);
    float body = 1. - smoothstep(.93, 1.03, d);
    // Water: the desktop upside down inside it, a dark rim, a bright skin.
    vec3 inside = texture(screen, (at - q * vec2(60., 90.)) / view).rgb;
    vec3 water = mix(inside * 1.1 + .05, vec3(.53, .88, .83), .38);
    water = mix(water, vec3(.03, .10, .11), smoothstep(.62, 1., d) * .75);
    water += .9 * (1. - smoothstep(0., .34, length(q - vec2(-.32, -.28))));
    water += .35 * smoothstep(.5, .95, q.y) * (1. - smoothstep(.9, 1., d));
    c = mix(c, water, body);
    a = max(a, body);
  }
  color = vec4(clamp(c, 0., 1.) * a, a);
}`;

const DROP_S = 0.46;
const END_S = 2.1;

export function splash(canvas: HTMLCanvasElement, screen: HTMLVideoElement, hit: { x: number; y: number }): void {
  const gl = canvas.getContext("webgl2", { premultipliedAlpha: true, antialias: false });
  if (!gl) return;
  const k = devicePixelRatio;
  canvas.width = innerWidth * k;
  canvas.height = innerHeight * k;
  const program = gl.createProgram();
  const shaders = [VERT, FRAG].map((text, i) => {
    const s = gl.createShader(i ? gl.FRAGMENT_SHADER : gl.VERTEX_SHADER)!;
    gl.shaderSource(s, text);
    gl.compileShader(s);
    gl.attachShader(program, s);
    return s;
  });
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.error(shaders.map((s) => gl.getShaderInfoLog(s)).join("\n"));
    return;
  }
  // biome-ignore lint: WebGL's useProgram is not a React hook
  gl.useProgram(program);
  const points = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, points);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const p = gl.getAttribLocation(program, "p");
  gl.enableVertexAttribArray(p);
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
  const picture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, picture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, screen);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.MIRRORED_REPEAT);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.MIRRORED_REPEAT);
  gl.viewport(0, 0, canvas.width, canvas.height);
  // Distances in the shader are tuned for a 1x display.
  const at = (name: string) => gl.getUniformLocation(program, name);
  gl.uniform2f(at("view"), canvas.width, canvas.height);
  gl.uniform2f(at("hit"), hit.x * k, hit.y * k);
  gl.uniform1f(at("drop"), DROP_S);
  const start = performance.now();
  const frame = () => {
    const t = (performance.now() - start) / 1000;
    if (t < END_S) {
      gl.uniform1f(at("t"), t);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      requestAnimationFrame(frame);
      return;
    }
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.deleteTexture(picture);
    gl.deleteBuffer(points);
    gl.deleteProgram(program);
  };
  frame();
}
