import{B as it,a as et,b as tt,c as Q,d as O,r as nt,t as ge,u as at,v as Me,y as rt}from"./chunk-MQX2FDUY.js";import{a as Vt}from"./chunk-66G6UKY3.js";import{b as Ht}from"./chunk-SQE76S5B.js";function st(e,n){if(typeof e!="object"&&typeof e!="function"||!e)return e;for(var t,a,r=st.call,i=typeof Symbol<"u"&&(t=e[Symbol.toPrimitive])!=null,s=i?1:2;s--;)if((i||typeof(t=n==="string"==!s?e.valueOf:e.toString)=="function")&&(typeof(a=i?r.call(t,e,n||"default"):r.call(t,e))!="object"&&typeof a!="function"||!a))return a;throw new TypeError(i?"@@toPrimitive must return a primitive value.":"Cannot convert object to primitive value")}function ut(e){var n=st(e,"string");return typeof n=="symbol"?n:n+""}function P(e,n,t){return(n=ut(n))in e?Object.defineProperty(e,n,{value:t,enumerable:!0,configurable:!0,writable:!0}):e[n]=t,e}function ot(e,n){var t=Object.keys(e);if(Object.getOwnPropertySymbols){var a=Object.getOwnPropertySymbols(e);n&&(a=a.filter(function(r){return Object.getOwnPropertyDescriptor(e,r).enumerable})),t.push.apply(t,a)}return t}function ae(e){for(var n=1;n<arguments.length;n++){var t=arguments[n]!=null?arguments[n]:{};n%2?ot(Object(t),!0).forEach(function(a){P(e,a,t[a])}):Object.getOwnPropertyDescriptors?Object.defineProperties(e,Object.getOwnPropertyDescriptors(t)):ot(Object(t)).forEach(function(a){Object.defineProperty(e,a,Object.getOwnPropertyDescriptor(t,a))})}return e}function qt(e){var n=typeof Symbol<"u"&&e[Symbol.iterator]||e["@@iterator"];if(Array.isArray(e)&&(n==null||n===(typeof Symbol<"u"&&[][Symbol.iterator])||n===[]["@@iterator"]))return e;if(n!=null){for(var t,a=[],r=n.call(e);!(t=r.next()).done;)a.push(t.value);return a}}function Xt(){throw new TypeError(`Invalid attempt to spread non-iterable instance.
In order to be iterable, non-array objects must have a [Symbol.iterator]() method.`)}function M(e){var n=qt(e);return n===e?et(e):n||tt(e)||Xt()}function q(e,n){if(!(e instanceof n))throw new TypeError("Cannot call a class as a function")}function lt(e,n){for(var t=0;t<n.length;t++){var a=n[t];a.enumerable=a.enumerable||!1,a.configurable=!0,"value"in a&&(a.writable=!0),Object.defineProperty(e,ut(a.key),a)}}function X(e,n,t){return n&&lt(e.prototype,n),t&&lt(e,t),Object.defineProperty(e,"prototype",{writable:!1}),e}function le(e){return le=Object.setPrototypeOf?Object.getPrototypeOf.bind():function(n){return n.__proto__||Object.getPrototypeOf(n)},le(e)}function dt(){try{var e=!Boolean.prototype.valueOf.call(Reflect.construct(Boolean,[],function(){}))}catch{}return(dt=function(){return!!e})()}function jt(e){if(e===void 0)throw new ReferenceError("this hasn't been initialised - super() hasn't been called");return e}function Yt(e,n){if(n&&(typeof n=="object"||typeof n=="function"))return n;if(n!==void 0)throw new TypeError("Derived constructors may only return object or undefined");return jt(e)}function $(e,n,t){return n=le(n),Yt(e,dt()?Reflect.construct(n,t||[],le(e).constructor):n.apply(e,t))}function Oe(e,n){return Oe=Object.setPrototypeOf?Object.setPrototypeOf.bind():function(t,a){return t.__proto__=a,t},Oe(e,n)}function K(e,n){if(typeof n!="function"&&n!==null)throw new TypeError("Super expression must either be null or a function");e.prototype=Object.create(n&&n.prototype,{constructor:{value:e,writable:!0,configurable:!0}}),Object.defineProperty(e,"prototype",{writable:!1}),n&&Oe(e,n)}function ve(e){"@babel/helpers - typeof";return ve=typeof Symbol=="function"&&typeof Symbol.iterator=="symbol"?function(n){return typeof n}:function(n){return n&&typeof Symbol=="function"&&n.constructor===Symbol&&n!==Symbol.prototype?"symbol":typeof n},ve(e)}function ee(e){return ve(e)==="object"&&e!==null&&"attribute"in e}function Pa(){var e=`
float sdf_circle(vec2 uv, float size) {
  return length(uv) - size;
}
`;return{name:"circle",glsl:e,uniforms:[]}}function La(e){var n,t=WebGL2RenderingContext,a=t.UNSIGNED_BYTE,r=(n=e?.color)!==null&&n!==void 0?n:{attribute:"color"};if(!ee(r)){var i=r,s=`
vec4 layer_fill() {
  return `.concat(rt(i),`;
}
`);return{name:"fill",uniforms:[],attributes:[],glsl:s}}var o=r.attribute,l=`
vec4 layer_fill(vec4 v_fillColor) {
  return v_fillColor;
}
`;return{name:"fill",uniforms:[],attributes:[{name:"fillColor",size:4,type:a,normalized:!0,source:o}],glsl:l}}function $t(e,n){if(typeof e=="string"){var t=nt(e).map(function(_){return _.toFixed(6)}),a=Q(t,4),r=a[0],i=a[1],s=a[2],o=a[3];return{glsl:"vec4(".concat(r,", ").concat(i,", ").concat(s,", ").concat(o,")"),attributes:[],needsNodeColors:!1}}if("node"in e&&e.node)return{glsl:e.node==="source"?"v_sourceColor":"v_targetColor",attributes:[],needsNodeColors:!0};var l=e;return{glsl:"v_".concat(n),attributes:[{name:"a_".concat(n),size:4,type:WebGL2RenderingContext.UNSIGNED_BYTE,normalized:!0,source:l.attribute,defaultValue:l.default}],needsNodeColors:!1}}function me(e){var n=e?.color;if(n===void 0){var t=`
// Plain solid color layer
vec4 layer_plain(EdgeContext ctx) {
  return v_color;
}
`;return{name:"plain",glsl:t,uniforms:[],attributes:[]}}var a=$t(n,"plainColor"),r=`
// Plain solid color layer
vec4 layer_plain(EdgeContext ctx) {
  return `.concat(a.glsl,`;
}
`);return{name:"plain",glsl:r,uniforms:[],attributes:a.attributes,needsNodeColors:a.needsNodeColors}}function Ia(){var e=`
// Position at parameter t \u2208 [0, 1]
vec2 path_straight_position(float t, vec2 source, vec2 target) {
  return mix(source, target, t);
}

// Total length of the path (analytical - more efficient than sampling)
float path_straight_length(vec2 source, vec2 target) {
  return length(target - source);
}
`;return{name:"straight",segments:1,minBodyLengthRatio:0,linearParameterization:!0,glsl:e,uniforms:[],attributes:[]}}function za(e){var n=e??{},t=n.segments,a=t===void 0?32:t,r=`
const float LOOP_PI = 3.141592653589793;

float loopWorldRadius() {
  float nodeWorldRadius = v_sourceNodeSize * u_correctionRatio / u_sizeRatio;
  return max(v_loopRadius * nodeWorldRadius, 0.001);
}

// Cubic B\xE9zier with P0 = P3 = source.
// Control points extend outward orthogonal to the node surface at exit/entry angles.
vec2 path_loop_position(float t, vec2 source, vec2 target) {
  float R = loopWorldRadius();
  float angle = v_loopAngle + (v_loopFixedOrientation > 0.5 ? u_cameraAngle : 0.0);
  float halfSpread = v_loopSpread * 0.5;

  float exitAngle = angle - halfSpread;
  float entryAngle = angle + halfSpread;

  // Control point distance: at t=0.5 the B\xE9zier reaches 0.75 * cpDist * cos(halfSpread)
  // from source. Solve for cpDist so the loop tip reaches exactly R.
  float cpDist = R / (0.75 * cos(halfSpread));

  vec2 cp1 = source + cpDist * vec2(cos(exitAngle), sin(exitAngle));
  vec2 cp2 = source + cpDist * vec2(cos(entryAngle), sin(entryAngle));

  float u = 1.0 - t;
  vec2 d1 = cp1 - source;
  vec2 d2 = cp2 - source;
  return source + 3.0 * t * u * (u * d1 + t * d2);
}

// Approximate arc length via chord sampling
float path_loop_length(vec2 source, vec2 target) {
  float len = 0.0;
  vec2 prev = path_loop_position(0.0, source, target);
  const int STEPS = 16;
  for (int i = 1; i <= STEPS; i++) {
    float t = float(i) / float(STEPS);
    vec2 cur = path_loop_position(t, source, target);
    len += length(cur - prev);
    prev = cur;
  }
  return len;
}
`;return{name:"loop",segments:a,glsl:r,needsNodeSize:!0,uniforms:[],attributes:[{name:"loopRadius",size:1,type:WebGL2RenderingContext.FLOAT},{name:"loopAngle",size:1,type:WebGL2RenderingContext.FLOAT},{name:"loopSpread",size:1,type:WebGL2RenderingContext.FLOAT},{name:"loopFixedOrientation",size:1,type:WebGL2RenderingContext.FLOAT}],variables:{loopRadius:{type:"number",default:4},loopAngle:{type:"number",default:Math.PI/4},loopSpread:{type:"number",default:80*Math.PI/180},loopFixedOrientation:{type:"number",default:0}},spread:{variable:"loopRadius",compute:function(s){return s+4}}}}var bt=Ht(Vt());function Kt(e){var n=e.type===WebGL2RenderingContext.FLOAT&&!e.normalized,t=e.type===WebGL2RenderingContext.UNSIGNED_BYTE&&e.size===4&&e.normalized;if(!n&&!t)throw new Error('Attribute "'.concat(e.name,'" is invalid: only non-normalized FLOAT and normalized UNSIGNED_BYTE with size 4 are supported.'));return e.normalized?1:e.size}function Ge(e){var n=0;return e.forEach(function(t){return n+=Kt(t)}),n}function Tt(e,n,t){var a=e==="VERTEX"?n.VERTEX_SHADER:n.FRAGMENT_SHADER,r=n.createShader(a);if(r===null)throw new Error("loadShader: error while creating the shader");n.shaderSource(r,t),n.compileShader(r);var i=n.getShaderParameter(r,n.COMPILE_STATUS);if(!i){var s=n.getShaderInfoLog(r);throw n.deleteShader(r),new Error(`loadShader: error while compiling the shader:
`.concat(s,`
`).concat(t))}return r}function Ue(e,n){return Tt("VERTEX",e,n)}function He(e,n){return Tt("FRAGMENT",e,n)}function Ve(e,n){var t=e.createProgram();if(t===null)throw new Error("loadProgram: error while creating the program.");var a,r;for(a=0,r=n.length;a<r;a++)e.attachShader(t,n[a]);e.linkProgram(t);var i=e.getProgramParameter(t,e.LINK_STATUS);if(!i){var s=e.getProgramInfoLog(t);throw e.deleteProgram(t),new Error("loadProgram: error while linking the program: ".concat(s))}return t}function ct(e){var n=e.gl,t=e.buffer,a=e.program,r=e.vertexShader,i=e.fragmentShader;n.deleteShader(r),n.deleteShader(i),n.deleteProgram(a),n.deleteBuffer(t)}function H(e){return e%1===0?e.toFixed(1):e.toString()}var te=new Map,qe=new Map,yt=0;function St(e,n){var t,a=(t=e.variables)===null||t===void 0||(t=t[n.source||n.name.replace(/^a_/,"")])===null||t===void 0?void 0:t.default,r=typeof a=="number"?a:typeof n.defaultValue=="number"?n.defaultValue:0;return H(r)}function Le(e,n,t){var a,r=arguments.length>3&&arguments[3]!==void 0?arguments[3]:function(s){return"v_".concat(s.name.replace(/^a_/,""))},i=[n,t].concat(M(e.uniforms.filter(function(s){return s.type==="float"}).map(function(s){var o;return H((o=s.value)!==null&&o!==void 0?o:0)})),M(((a=e.attributes)!==null&&a!==void 0?a:[]).map(r)));return"sdf_".concat(e.name,"(").concat(i.join(", "),")")}function Zt(e){var n,t=e.name,a=e.uniforms.filter(function(s){return s.type==="float"&&s.value!==void 0&&s.value!==0}).map(function(s){return"".concat(s.name.replace("u_",""),"=").concat(s.value)}).sort(),r=((n=e.attributes)!==null&&n!==void 0?n:[]).map(function(s){var o;return"".concat(s.name,"@").concat((o=s.source)!==null&&o!==void 0?o:"","=").concat(St(e,s))}),i=[].concat(M(a),M(r));return i.length>0&&(t+="#"+i.join("#")),t}function Qt(e){var n=Zt(e);if(!te.has(n)){var t={},a=O(e.uniforms),r;try{for(a.s();!(r=a.n()).done;){var i=r.value;i.type==="float"&&i.value!==void 0&&(t[i.name]=i.value)}}catch(s){a.e(s)}finally{a.f()}te.set(n,{shape:e,uniformValues:t,slug:n}),qe.set(n,yt++)}return n}function ka(e){return te.get(e)}function Ma(e){var n;return(n=te.get(e))===null||n===void 0?void 0:n.shape}function Jt(e){var n;return(n=qe.get(e))!==null&&n!==void 0?n:-1}function Oa(){return Array.from(te.keys())}function Ga(e){var n,t;return(n=(t=te.get(e))===null||t===void 0?void 0:t.shape.glsl)!==null&&n!==void 0?n:""}function Rt(e){var n=[],t=new Set,a=new Set,r=/mat2 rotate2D\(float angle\)\s*\{[^}]+\}/,i=O(e),s;try{for(i.s();!(s=i.n()).done;){var o=s.value;if(!a.has(o.name)){a.add(o.name);var l=o.glsl;r.test(l)&&(t.has("rotate2D")?l=l.replace(r,""):t.add("rotate2D")),n.push(l)}}}catch(_){i.e(_)}finally{i.f()}return n.join(`
`)}function en(){return Rt(Array.from(te.values()).map(function(e){return e.shape}))}function tn(e){var n=Array.from(te.entries());if(n.length===0)return`
float querySDF(int shapeId, vec2 uv, float size) {
  return length(uv) - size;
}
`;var t=n.map(function(a,r){var i=Q(a,2),s=i[0],o=i[1].shape,l=Le(o,"uv","size",function(_){var b=_.name.replace(/^a_/,"");return e!=null&&e.has(b)?"g_".concat(b):St(o,_)});return"    case ".concat(r,": return ").concat(l,"; // ").concat(s)}).join(`
`);return`
float querySDF(int shapeId, vec2 uv, float size) {
  switch (shapeId) {
`.concat(t,`
    default: return length(uv) - size;
  }
}
`)}function Xe(e){return Rt(e)}function ye(e){return M(new Map(e.flatMap(function(n){return n.uniforms}).map(function(n){return[n.name,n]})).values())}function nn(e,n){if(e.length===0)return`
void queryNodeSDF(int shapeId, vec2 uv, float size) {
  context.sdf = length(uv) - size;
  context.inradiusFactor = 1.0;
}
`;var t=function(T){return Le(T,"uv","size")},a=function(T){var S,x;return(S=T.inradiusFactorGLSL)!==null&&S!==void 0?S:H((x=T.inradiusFactor)!==null&&x!==void 0?x:1)};if(e.length===1){var r=e[0];return`
void queryNodeSDF(int shapeId, vec2 uv, float size) {
  context.sdf = `.concat(t(r),`;
  context.inradiusFactor = `).concat(a(r),`;
}
`)}var i=e.map(function(b,T){return"    case ".concat(T,": // ").concat(b.name,`
      context.sdf = `).concat(t(b),`;
      context.inradiusFactor = `).concat(a(b),`;
      break;`)}).join(`
`),s=e[0],o="",l="shapeId";if(n&&n.length>1){var _=n.map(function(b,T){return"    case ".concat(b,": return ").concat(T,"; // ").concat(e[T].name)}).join(`
`);o=`
int globalToLocalShapeId(int globalId) {
  switch (globalId) {
`.concat(_,`
    default: return 0;
  }
}
`),l="globalToLocalShapeId(shapeId)"}return"".concat(o,`
void queryNodeSDF(int shapeId, vec2 uv, float size) {
  switch (`).concat(l,`) {
`).concat(i,`
    default:
      context.sdf = `).concat(t(s),`;
      context.inradiusFactor = `).concat(a(s),`;
  }
}
`)}function Ba(){te.clear(),qe.clear(),yt=0}var At={right:0,left:1,above:2,below:3,over:4},je=5,Ua=3,Et=`
float matrixScaleX = length(vec2(u_matrix[0][0], u_matrix[1][0]));
float nodeRadiusGraphSpace = nodeSize * u_correctionRatio / u_sizeRatio * 2.0;
float nodeRadiusNDC = nodeRadiusGraphSpace * matrixScaleX;
float nodeRadiusPixels = nodeRadiusNDC * u_resolution.x / 2.0;
`,an=`
mat2 rotate2D(float angle) {
  float c = cos(angle);
  float s = sin(angle);
  return mat2(c, -s, s, c);
}
`,Dt=`
vec2 getLabelDirection(float positionMode) {
  if (positionMode < 0.5) return vec2(1.0, 0.0);   // Right
  if (positionMode < 1.5) return vec2(-1.0, 0.0);  // Left
  if (positionMode < 2.5) return vec2(0.0, -1.0);  // Above
  if (positionMode < 3.5) return vec2(0.0, 1.0);   // Below
  return vec2(0.0);                                 // Over (centered)
}
`,rn=`
float sdfBox(vec2 p, vec2 halfSize) {
  vec2 d = abs(p) - halfSize;
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
}
`,on=`
float sdfRotatedBox(vec2 p, vec2 halfSize, float angle) {
  float c = cos(-angle);
  float s = sin(-angle);
  vec2 rotatedP = mat2(c, -s, s, c) * p;
  return sdfBox(rotatedP, halfSize);
}
`,ln=`
float sdfRoundedBox(vec2 p, vec2 halfSize, float radius) {
  vec2 d = abs(p) - halfSize + radius;
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - radius;
}
`,sn=`
float sdfRoundedRotatedBox(vec2 p, vec2 halfSize, float angle, float radius) {
  float c = cos(-angle);
  float s = sin(-angle);
  vec2 rotatedP = mat2(c, -s, s, c) * p;
  return sdfRoundedBox(rotatedP, halfSize, radius);
}
`,Ct=`
vec2 labelBoxCenter(float positionMode, float labelStart, vec2 halfSize, float textHalfY) {
  if (positionMode < 0.5) return vec2(labelStart + halfSize.x, 0.0);    // right
  if (positionMode < 1.5) return vec2(-(labelStart + halfSize.x), 0.0); // left
  if (positionMode < 2.5) return vec2(0.0, -(labelStart + textHalfY));  // above
  if (positionMode < 3.5) return vec2(0.0, labelStart + textHalfY);     // below
  return vec2(0.0);                                                     // over
}
`,Ye=2,ne=`
uniform float u_minNodeSize;
vec4 readNodeData(sampler2D nodeDataTexture, int nodeDataTextureWidth, int nodeIndex) {
  int t = nodeIndex * `.concat(Ye,`;
  ivec2 coord = ivec2(t % nodeDataTextureWidth, t / nodeDataTextureWidth);
  vec4 data = texelFetch(nodeDataTexture, coord, 0);
  data.z = max(data.z, u_minNodeSize);
  return data;
}
`),se=`
vec4 readNodeFlags(sampler2D nodeDataTexture, int nodeDataTextureWidth, int nodeIndex) {
  int t = nodeIndex * `.concat(Ye,` + 1;
  ivec2 coord = ivec2(t % nodeDataTextureWidth, t / nodeDataTextureWidth);
  return texelFetch(nodeDataTexture, coord, 0);
}
`),un=`
vec4 readNodeColor(sampler2D nodeDataTexture, int nodeDataTextureWidth, int nodeIndex) {
  int t = nodeIndex * `.concat(Ye,` + 1;
  ivec2 coord = ivec2(t % nodeDataTextureWidth, t / nodeDataTextureWidth);
  vec4 texel = texelFetch(nodeDataTexture, coord, 0);
  float r = floor(texel.b / 65536.0);
  float g = floor(mod(texel.b, 65536.0) / 256.0);
  float b = mod(texel.b, 256.0);
  return vec4(r / 255.0, g / 255.0, b / 255.0, texel.a);
}
`),ce=`
vec4 readFrameTexel(sampler2D frameTexture, int frameTextureWidth, int index) {
  ivec2 coord = ivec2(index % frameTextureWidth, index / frameTextureWidth);
  return texelFetch(frameTexture, coord, 0);
}
`;function dn(e,n){var t=function(s){return Le(s,"uv","size")};if(e.length===1)return{code:ft(t(e[0])),multiShape:!1};var a=e.map(function(i,s){return"    case ".concat(n?n[s]:s,": return ").concat(t(i),";")}).join(`
`),r=`
float queryShapeSDF(int shapeId, vec2 uv, float size) {
  switch (shapeId) {
`.concat(a,`
    default: return `).concat(t(e[0]),`;
  }
}
int g_shapeId;
`).concat(ft("queryShapeSDF(g_shapeId, uv, size)"),`
`);return{code:r,multiShape:!0}}function ft(e){return`
float findEdgeDistance(vec2 direction, float size) {
  float lo = 0.0, hi = 2.0;
  for (int i = 0; i < 8; i++) {
    float mid = (lo + hi) * 0.5;
    vec2 uv = direction * mid;
    if (`.concat(e,` < 0.0) lo = mid; else hi = mid;
  }
  return (lo + hi) * 0.5;
}
`)}function cn(e,n){for(;!{}.hasOwnProperty.call(e,n)&&(e=le(e))!==null;);return e}function Be(){return Be=typeof Reflect<"u"&&Reflect.get?Reflect.get.bind():function(e,n,t){var a=cn(e,n);if(a){var r=Object.getOwnPropertyDescriptor(a,n);return r.get?r.get.call(arguments.length<3?e:t):r.value}},Be.apply(null,arguments)}function V(e,n,t,a){var r=Be(le(1&a?e.prototype:e),n,t);return 2&a&&typeof r=="function"?function(i){return r.apply(t,i)}:r}var fn=1024,hn=1.5,Pt=-1,gn=(function(){function e(n,t){var a=arguments.length>2&&arguments[2]!==void 0?arguments[2]:fn;q(this,e),P(this,"texture",null),P(this,"dirty",!1),P(this,"dirtyRangeStart",1/0),P(this,"dirtyRangeEnd",-1),P(this,"indexMap",new Map),P(this,"keys",[]),P(this,"freeIndices",[]),P(this,"nextIndex",0),this.gl=n,this.maxTextureSize=n.getParameter(n.MAX_TEXTURE_SIZE),this.TEXELS_PER_ITEM=t,this.capacity=this.roundUpToPowerOfTwo(a);var r=this.computeTextureDimensions(this.capacity);this.textureWidth=r.width,this.textureHeight=r.height,this.data=new Float32Array(this.textureWidth*this.textureHeight*4),this.createTexture()}return X(e,[{key:"computeTextureDimensions",value:function(t){var a=t*this.TEXELS_PER_ITEM,r=Math.min(a,this.maxTextureSize),i=Math.ceil(a/r);return{width:r,height:i}}},{key:"roundUpToPowerOfTwo",value:function(t){return Math.pow(2,Math.ceil(Math.log2(Math.max(1,t))))}},{key:"createTexture",value:function(){var t=this.gl;this.texture=t.createTexture(),t.activeTexture(t.TEXTURE0),t.bindTexture(t.TEXTURE_2D,this.texture),t.texImage2D(t.TEXTURE_2D,0,t.RGBA32F,this.textureWidth,this.textureHeight,0,t.RGBA,t.FLOAT,this.data),t.texParameteri(t.TEXTURE_2D,t.TEXTURE_MIN_FILTER,t.NEAREST),t.texParameteri(t.TEXTURE_2D,t.TEXTURE_MAG_FILTER,t.NEAREST),t.texParameteri(t.TEXTURE_2D,t.TEXTURE_WRAP_S,t.CLAMP_TO_EDGE),t.texParameteri(t.TEXTURE_2D,t.TEXTURE_WRAP_T,t.CLAMP_TO_EDGE),t.bindTexture(t.TEXTURE_2D,null)}},{key:"resize",value:function(t){if(!(t<=this.capacity)){var a=this.roundUpToPowerOfTwo(Math.ceil(t*hn)),r=this.gl,i=this.computeTextureDimensions(a),s=new Float32Array(i.width*i.height*4);s.set(this.data),this.texture&&r.deleteTexture(this.texture),this.data=s,this.capacity=a,this.textureWidth=i.width,this.textureHeight=i.height,this.createTexture(),this.dirty=!0,this.dirtyRangeStart=0,this.dirtyRangeEnd=this.nextIndex}}},{key:"allocate",value:function(t){var a=this.indexMap.get(t);if(a!==void 0)return a;var r;return this.freeIndices.length>0?r=this.freeIndices.pop():(r=this.nextIndex++,r>=this.capacity&&this.resize(r+1)),this.indexMap.set(t,r),this.keys[r]=t,r}},{key:"free",value:function(t){var a=this.indexMap.get(t);if(a!==void 0){this.indexMap.delete(t),this.keys[a]=void 0,this.freeIndices.push(a);for(var r=a*this.TEXELS_PER_ITEM*4,i=0;i<this.TEXELS_PER_ITEM*4;i++)this.data[r+i]=0;this.markDirty(a)}}},{key:"getKeyAt",value:function(t){return this.keys[t]}},{key:"getIndex",value:function(t){var a;return(a=this.indexMap.get(t))!==null&&a!==void 0?a:-1}},{key:"has",value:function(t){return this.indexMap.has(t)}},{key:"markDirty",value:function(t){this.dirty=!0,this.dirtyRangeStart=Math.min(this.dirtyRangeStart,t),this.dirtyRangeEnd=Math.max(this.dirtyRangeEnd,t+1)}},{key:"upload",value:function(){if(!(!this.dirty||!this.texture)){var t=this.gl,a=this.textureWidth;t.activeTexture(t.TEXTURE0),t.bindTexture(t.TEXTURE_2D,this.texture);var r=this.dirtyRangeStart*this.TEXELS_PER_ITEM,i=Math.min(this.dirtyRangeEnd*this.TEXELS_PER_ITEM,this.capacity*this.TEXELS_PER_ITEM);if(r<i)for(var s=Math.floor(r/a),o=Math.floor((i-1)/a),l=s;l<=o;l++){var _=l*a,b=Math.min(_+a,this.capacity*this.TEXELS_PER_ITEM),T=Math.max(r,_),S=Math.min(i,b);if(T<S){var x=T-_,m=S-T,f=this.data.subarray(T*4,S*4);t.texSubImage2D(t.TEXTURE_2D,0,x,l,m,1,t.RGBA,t.FLOAT,f)}}t.bindTexture(t.TEXTURE_2D,null),this.dirty=!1,this.dirtyRangeStart=1/0,this.dirtyRangeEnd=-1}}},{key:"bind",value:function(t){var a=this.gl;a.activeTexture(a.TEXTURE0+t),a.bindTexture(a.TEXTURE_2D,this.texture)}},{key:"getTexture",value:function(){return this.texture}},{key:"getCapacity",value:function(){return this.capacity}},{key:"getTextureWidth",value:function(){return this.textureWidth}},{key:"getTextureHeight",value:function(){return this.textureHeight}},{key:"getTexelsPerItem",value:function(){return this.TEXELS_PER_ITEM}},{key:"getCount",value:function(){return this.indexMap.size}},{key:"getHighWaterMark",value:function(){return this.nextIndex}},{key:"isDirty",value:function(){return this.dirty}},{key:"clear",value:function(){this.indexMap.clear(),this.keys=[],this.freeIndices=[],this.nextIndex=0,this.data.fill(0),this.dirty=!0,this.dirtyRangeStart=0,this.dirtyRangeEnd=this.capacity}},{key:"restore",value:function(){this.createTexture(),this.dirty=!1,this.dirtyRangeStart=1/0,this.dirtyRangeEnd=-1}},{key:"kill",value:function(){this.texture&&(this.gl.deleteTexture(this.texture),this.texture=null),this.indexMap.clear(),this.keys=[],this.freeIndices=[]}}])})();function Z(e){var n={},t={},a=0,r=O(e),i;try{for(r.s();!(i=r.n()).done;){var s=i.value,o=O(s.attributes),l;try{for(o.s();!(l=o.n()).done;){var _=l.value,b=_.name.replace(/^a_/,"");b in n||(n[b]=a,t[b]=_,a+=_.size)}}catch(T){o.e(T)}finally{o.f()}}}catch(T){r.e(T)}finally{r.f()}return{floatsPerItem:a,texelsPerItem:Math.max(1,Math.ceil(a/4)),offsets:n,specs:t}}var Ie=(function(e){function n(t,a,r){var i;return q(this,n),i=$(this,n,[t,a.texelsPerItem,r]),i.floatsPerItem=a.floatsPerItem,i}return K(n,e),X(n,[{key:"updateAllAttributes",value:function(a,r){var i=this.indexMap.get(a);i===void 0&&(i=this.allocate(a));for(var s=i*this.TEXELS_PER_ITEM*4,o=Math.min(r.length,this.floatsPerItem),l=0;l<o;l++)this.data[s+l]=r[l];this.markDirty(i)}},{key:"updateAllAttributesAtRow",value:function(a,r){a>=this.capacity&&this.resize(a+1);for(var i=a*this.TEXELS_PER_ITEM*4,s=Math.min(r.length,this.floatsPerItem),o=0;o<s;o++)this.data[i+o]=r[o];this.markDirty(a)}}])})(gn);function ze(e,n,t){for(var a=[],r=new Set,i=0;i<e.length;i++){var s=e[i],o=O(s.attributes),l;try{for(o.s();!(l=o.n()).done;){var _=l.value,b=_.name.replace(/^a_/,"");if(!r.has(b)){r.add(b);var T=n.offsets[b];if(T!==void 0){var S=t?.get(i);a.push({sourceKey:_.source||b,packedOffset:T,size:_.size,isColor:_.size===4&&!!_.normalized,defaultNum:typeof _.defaultValue=="number"?_.defaultValue:_.defaultValue===!0?1:0,defaultColor:typeof _.defaultValue=="string"?_.defaultValue:"",sourceIndex:i,hasLifecycleHook:!!(S!=null&&S.getAttributeData)})}}}}catch(x){o.e(x)}finally{o.f()}}return a}function Fe(e,n,t,a,r,i){t.fill(0);for(var s=0,o=e.length;s<o;s++){var l=e[s],_=l.packedOffset,b=void 0;if(l.hasLifecycleHook){var T=r.get(l.sourceIndex-i);b=T.getAttributeData(n,l.sourceKey),b===null&&(b=n[l.sourceKey])}else b=n[l.sourceKey];if(l.isColor){var S=typeof b=="string"?b:l.defaultColor||a,x=at(S),m=Q(x,4),f=m[0],d=m[1],u=m[2],c=m[3];t[_]=f/255,t[_+1]=d/255,t[_+2]=u/255,t[_+3]=c/255}else if(l.size===1)t[_]=typeof b=="number"?b:typeof b=="boolean"?b?1:0:l.defaultNum;else{var v=Array.isArray(b)?b:null;if(v)for(var p=0;p<l.size;p++){var h;t[_+p]=(h=v[p])!==null&&h!==void 0?h:0}}}}var Ae=["r","g","b","a"];function de(e,n){var t=e.offsets,a=e.specs,r=e.texelsPerItem,i=e.floatsPerItem,s=Object.keys(t);if(s.length===0||i===0)return{fetchCode:"",varyingAssignments:""};var o=n.varPrefix,l=n.baseTexelExpr,_=n.textureWidthUniform,b=n.textureSamplerUniform,T=n.outputPrefix,S=T===void 0?"v_":T,x=[];x.push("  int ".concat(o,"BaseTexel = ").concat(l,";")),x.push("");for(var m=0;m<r;m++)x.push("  ivec2 ".concat(o,"Coord").concat(m," = ivec2((").concat(o,"BaseTexel + ").concat(m,") % ").concat(_,", (").concat(o,"BaseTexel + ").concat(m,") / ").concat(_,");")),x.push("  vec4 ".concat(o,"Texel").concat(m," = texelFetch(").concat(b,", ").concat(o,"Coord").concat(m,", 0);"));x.push("");for(var f=[],d=function(){var p=c[u],h=a[p],g=t[p],E=Math.floor(g/4),R=g%4,z="".concat(o,"Texel").concat(E),A="".concat(o,"Texel").concat(E+1),I="".concat(o,"Fetched_").concat(p);if(h.size===1)x.push("  float ".concat(I," = ").concat(z,".").concat(Ae[R],";"));else if(h.size===4&&R===0)x.push("  vec4 ".concat(I," = ").concat(z,";"));else{var y=R+h.size;if(y<=4){var N="vec".concat(h.size),D=Ae.slice(R,y).join("");x.push("  ".concat(N," ").concat(I," = ").concat(z,".").concat(D,";"))}else{var C=h.size===4?"vec4":"vec".concat(h.size),W=Ae.slice(R).map(function(L){return"".concat(z,".").concat(L)}),F=Ae.slice(0,y-4).map(function(L){return"".concat(A,".").concat(L)}),w=[].concat(M(W),M(F)).join(", ");x.push("  ".concat(C," ").concat(I," = ").concat(C,"(").concat(w,");"))}}f.push("  ".concat(S).concat(p," = ").concat(I,";"))},u=0,c=s;u<c.length;u++)d();return{fetchCode:x.join(`
`),varyingAssignments:f.join(`
`)}}function $e(e,n,t){if(!(!n||t.type==="sampler2D"))switch(t.type){case"float":e.uniform1f(n,t.value);break;case"int":case"bool":e.uniform1i(n,t.value);break;case"vec2":e.uniform2fv(n,t.value);break;case"vec3":e.uniform3fv(n,t.value);break;case"vec4":e.uniform4fv(n,t.value);break;case"mat3":e.uniformMatrix3fv(n,!1,t.value);break;case"mat4":e.uniformMatrix4fv(n,!1,t.value);break}}var vn=P(P(P(P(P(P(P(P({},WebGL2RenderingContext.BOOL,1),WebGL2RenderingContext.BYTE,1),WebGL2RenderingContext.UNSIGNED_BYTE,1),WebGL2RenderingContext.SHORT,2),WebGL2RenderingContext.UNSIGNED_SHORT,2),WebGL2RenderingContext.INT,4),WebGL2RenderingContext.UNSIGNED_INT,4),WebGL2RenderingContext.FLOAT,4);function Ee(e){var n=e.match(/^(#version[^\n]*\n)/);return n?n[1]+`#define PICKING_MODE
`+e.slice(n[1].length):`#define PICKING_MODE
`+e}var ue=(function(){function e(n,t,a){q(this,e),P(this,"floats",new Float32Array),P(this,"ints",new Uint32Array),P(this,"constantArray",new Float32Array),P(this,"capacity",0),P(this,"verticesCount",0),P(this,"bufferGeneration",0),P(this,"uploadedGeneration",new Map),P(this,"constantBufferGeneration",0),P(this,"uploadedConstantGeneration",new Map),P(this,"renderOffset",0),P(this,"renderCount",-1),P(this,"debugStats",{drawCalls:0,verticesDrawn:0,bufferUploadBytes:0}),P(this,"shadersLogged",!1),P(this,"pickProgram",null);var r=this.getDefinition();if(this.VERTICES=r.VERTICES,this.VERTEX_SHADER_SOURCE=r.VERTEX_SHADER_SOURCE,this.FRAGMENT_SHADER_SOURCE=r.FRAGMENT_SHADER_SOURCE,this.UNIFORMS=r.UNIFORMS,this.ATTRIBUTES=r.ATTRIBUTES,this.METHOD=r.METHOD,this.CONSTANT_ATTRIBUTES="CONSTANT_ATTRIBUTES"in r?r.CONSTANT_ATTRIBUTES:[],this.CONSTANT_DATA="CONSTANT_DATA"in r?r.CONSTANT_DATA:[],this.isInstanced="CONSTANT_ATTRIBUTES"in r,this.ATTRIBUTES_ITEMS_COUNT=Ge(this.ATTRIBUTES),this.STRIDE=this.VERTICES*this.ATTRIBUTES_ITEMS_COUNT,this.renderer=a,this.normalProgram=this.getProgramInfo("normal",n,r.VERTEX_SHADER_SOURCE,r.FRAGMENT_SHADER_SOURCE,null),this.pickProgram=this.getProgramInfo("pick",n,Ee(r.VERTEX_SHADER_SOURCE),Ee(r.FRAGMENT_SHADER_SOURCE),null),this.isInstanced){var i=Ge(this.CONSTANT_ATTRIBUTES);if(this.CONSTANT_DATA.length!==this.VERTICES)throw new Error("Program: error while getting constant data (expected ".concat(this.VERTICES," items, received ").concat(this.CONSTANT_DATA.length," instead)"));this.constantArray=new Float32Array(this.CONSTANT_DATA.length*i);for(var s=0;s<this.CONSTANT_DATA.length;s++){var o=this.CONSTANT_DATA[s];if(o.length!==i)throw new Error("Program: error while getting constant data (one vector has ".concat(o.length," items instead of ").concat(i,")"));for(var l=0;l<o.length;l++)this.constantArray[s*i+l]=o[l]}this.STRIDE=this.ATTRIBUTES_ITEMS_COUNT}}return X(e,[{key:"kill",value:function(){ct(this.normalProgram),this.pickProgram&&ct(this.pickProgram)}},{key:"resetDebugStats",value:function(){this.debugStats.drawCalls=0,this.debugStats.verticesDrawn=0,this.debugStats.bufferUploadBytes=0}},{key:"getProgramInfo",value:function(t,a,r,i,s){var o=a.createBuffer();if(o===null)throw new Error("Program: error while creating the WebGL buffer.");var l=Ue(a,r),_=He(a,i),b=Ve(a,[l,_]),T={};this.UNIFORMS.forEach(function(m){var f=a.getUniformLocation(b,m);f&&(T[m]=f)});var S={};this.ATTRIBUTES.forEach(function(m){S[m.name]=a.getAttribLocation(b,m.name)});var x;if(this.isInstanced&&(this.CONSTANT_ATTRIBUTES.forEach(function(m){S[m.name]=a.getAttribLocation(b,m.name)}),x=a.createBuffer(),x===null))throw new Error("Program: error while creating the WebGL constant buffer.");return{name:t,program:b,gl:a,frameBuffer:s,buffer:o,constantBuffer:x||{},uniformLocations:T,attributeLocations:S,isPicking:t==="pick",vertexShader:l,fragmentShader:_}}},{key:"bindProgram",value:function(t){var a=this,r=0,i=t.gl,s=t.buffer;if(this.isInstanced){if(i.bindBuffer(i.ARRAY_BUFFER,t.constantBuffer),r=0,this.CONSTANT_ATTRIBUTES.forEach(function(b){return r+=a.bindAttribute(b,t,r,!1)}),this.uploadedConstantGeneration.get(t.constantBuffer)!==this.constantBufferGeneration){var l;i.bufferData(i.ARRAY_BUFFER,this.constantArray,i.STATIC_DRAW),this.uploadedConstantGeneration.set(t.constantBuffer,this.constantBufferGeneration),(l=this.renderer)!==null&&l!==void 0&&l.getSetting("DEBUG_logRenderStats")&&(this.debugStats.bufferUploadBytes+=this.constantArray.byteLength)}if(i.bindBuffer(i.ARRAY_BUFFER,t.buffer),r=this.renderOffset*this.ATTRIBUTES_ITEMS_COUNT*Float32Array.BYTES_PER_ELEMENT,this.ATTRIBUTES.forEach(function(b){return r+=a.bindAttribute(b,t,r,!0)}),this.uploadedGeneration.get(s)!==this.bufferGeneration){var _;i.bufferData(i.ARRAY_BUFFER,this.floats,i.DYNAMIC_DRAW),this.uploadedGeneration.set(s,this.bufferGeneration),(_=this.renderer)!==null&&_!==void 0&&_.getSetting("DEBUG_logRenderStats")&&(this.debugStats.bufferUploadBytes+=this.floats.byteLength)}}else if(i.bindBuffer(i.ARRAY_BUFFER,s),r=0,this.ATTRIBUTES.forEach(function(b){return r+=a.bindAttribute(b,t,r)}),this.uploadedGeneration.get(s)!==this.bufferGeneration){var o;i.bufferData(i.ARRAY_BUFFER,this.floats,i.DYNAMIC_DRAW),this.uploadedGeneration.set(s,this.bufferGeneration),(o=this.renderer)!==null&&o!==void 0&&o.getSetting("DEBUG_logRenderStats")&&(this.debugStats.bufferUploadBytes+=this.floats.byteLength)}i.bindBuffer(i.ARRAY_BUFFER,null)}},{key:"unbindProgram",value:function(t){var a=this;this.isInstanced?(this.CONSTANT_ATTRIBUTES.forEach(function(r){return a.unbindAttribute(r,t,!1)}),this.ATTRIBUTES.forEach(function(r){return a.unbindAttribute(r,t,!0)})):this.ATTRIBUTES.forEach(function(r){return a.unbindAttribute(r,t)})}},{key:"bindAttribute",value:function(t,a,r,i){var s=vn[t.type];if(typeof s!="number")throw new Error('Program.bind: yet unsupported attribute type "'.concat(t.type,'"'));var o=a.attributeLocations[t.name],l=a.gl;if(o!==-1){l.enableVertexAttribArray(o);var _=this.isInstanced?(i?this.ATTRIBUTES_ITEMS_COUNT:Ge(this.CONSTANT_ATTRIBUTES))*Float32Array.BYTES_PER_ELEMENT:this.ATTRIBUTES_ITEMS_COUNT*Float32Array.BYTES_PER_ELEMENT;l.vertexAttribPointer(o,t.size,t.type,t.normalized||!1,_,r),this.isInstanced&&i&&l.vertexAttribDivisor(o,1)}return t.size*s}},{key:"unbindAttribute",value:function(t,a,r){var i=a.attributeLocations[t.name],s=a.gl;i!==-1&&(s.disableVertexAttribArray(i),this.isInstanced&&r&&s.vertexAttribDivisor(i,0))}},{key:"reallocate",value:function(t){t!==this.capacity&&(this.capacity=t,this.verticesCount=this.VERTICES*t,this.floats=new Float32Array(this.isInstanced?this.capacity*this.ATTRIBUTES_ITEMS_COUNT:this.verticesCount*this.ATTRIBUTES_ITEMS_COUNT),this.ints=new Uint32Array(this.floats.buffer),this.invalidateBuffers())}},{key:"invalidateBuffers",value:function(){this.bufferGeneration++,this.constantBufferGeneration++}},{key:"hasNothingToRender",value:function(){return this.verticesCount===0}},{key:"setTypedUniform",value:function(t,a){var r;$e(a.gl,(r=a.uniformLocations[t.name])!==null&&r!==void 0?r:null,t)}},{key:"renderProgram",value:function(t,a){var r=a.gl,i=a.program,s=a.isPicking;s?r.disable(r.BLEND):r.enable(r.BLEND),r.useProgram(i),this.setUniforms(t,a),this.drawWebGL(this.METHOD,a)}},{key:"render",value:function(t,a,r){var i;if(!this.shadersLogged&&(i=this.renderer)!==null&&i!==void 0&&i.getSetting("DEBUG_logShaders")&&(this.shadersLogged=!0,console.log("[sigma] DEBUG_logShaders: ".concat(this.constructor.name),{normal:{vertexShaderSource:this.VERTEX_SHADER_SOURCE,fragmentShaderSource:this.FRAGMENT_SHADER_SOURCE},pick:{vertexShaderSource:Ee(this.VERTEX_SHADER_SOURCE),fragmentShaderSource:Ee(this.FRAGMENT_SHADER_SOURCE)}})),!this.hasNothingToRender()){this.renderOffset=a??0,this.renderCount=r??-1;var s=this.normalProgram.gl;if(s.bindFramebuffer(s.FRAMEBUFFER,null),s.viewport(0,0,t.width*t.pixelRatio,t.height*t.pixelRatio),this.bindProgram(this.normalProgram),this.renderProgram(t,this.normalProgram),this.unbindProgram(this.normalProgram),this.pickProgram&&t.pickingFrameBuffer){var o=Math.ceil(t.width*t.pixelRatio/t.downSizingRatio),l=Math.ceil(t.height*t.pixelRatio/t.downSizingRatio);s.bindFramebuffer(s.FRAMEBUFFER,t.pickingFrameBuffer),s.viewport(0,0,o,l),this.bindProgram(this.pickProgram),this.renderProgram(t,this.pickProgram),this.unbindProgram(this.pickProgram),s.bindFramebuffer(s.FRAMEBUFFER,null),s.viewport(0,0,t.width*t.pixelRatio,t.height*t.pixelRatio)}}}},{key:"drawWebGL",value:function(t,a){var r,i=a.gl,s=this.renderCount>=0?this.renderCount:this.capacity;(r=this.renderer)!==null&&r!==void 0&&r.getSetting("DEBUG_logRenderStats")&&(this.debugStats.drawCalls++,this.debugStats.verticesDrawn+=s*this.VERTICES),this.isInstanced?i.drawArraysInstanced(t,0,this.VERTICES,s):i.drawArrays(t,this.renderOffset*this.VERTICES,s*this.VERTICES)}}])})(),mn=2,pn=7,Ha={below:0,above:1,left:2,right:3};function _n(){var e=`#version 300 es
precision highp float;

uniform mat3 u_matrix;
uniform vec2 u_resolution;
uniform float u_labelPixelSnapping;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
uniform float u_pixelRatio;
uniform float u_labelMargin;
uniform float u_zoomLabelSizeRatio;

uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_nodeFrameTexture;
uniform int u_nodeFrameTextureWidth;

// Atlas size is fixed at 2048\xD72048 \u2014 matches AttachmentManager.ATLAS_SIZE.
uniform sampler2D u_atlasTexture;
const vec2 u_atlasSize = vec2(2048.0);

// Per-instance
in float a_nodeIndex;           // node-data texture index
in vec4 a_atlasRect;            // x, y, width, height in atlas pixels
in vec2 a_attachmentSize;       // attachment dimensions (CSS px)
in float a_positionMode;        // label position: 0=right 1=left 2=above 3=below 4=over
in float a_attachmentPlacement; // 0=below 1=above 2=left 3=right (relative to label)
in float a_labelWidth;          // label width (CSS px)
in float a_labelHeight;         // label height: font line box (CSS px)
in float a_textHeight;          // actual glyph height (CSS px)
in float a_labelAngle;          // label rotation angle (radians)

// Per-vertex (constant)
in vec2 a_quadCorner;           // [-1,-1], [1,-1], [-1,1], [1,1]

out vec2 v_texCoord;

`.concat(ne,`
`).concat(se,`
`).concat(ce,`
`).concat(Ct,`
`).concat(an,`

void main() {
  int nodeIdx = int(a_nodeIndex);

  // Node data: (x, y, size, shapeId).
  vec4 nodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  vec2 nodePos = nodeData.xy;
  float nodeSize = nodeData.z;

  // Normalized edge distance from the shared frame texture (the frame-pass ran
  // the SDF search once; we just read the result).
  float edgeDist = readFrameTexel(u_nodeFrameTexture, u_nodeFrameTextureWidth, nodeIdx).r;

  // Per-node label rotation alignment: 0 = viewport, 1 = label turns with camera.
  float labelRotation = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx).g;

  vec3 nodeClip = u_matrix * vec3(nodePos, 1.0);

  // Node radius in physical pixels (matches label/background).
  float matrixScaleX = length(vec2(u_matrix[0][0], u_matrix[1][0]));
  float nodeRadiusGraphSpace = nodeSize * u_correctionRatio / u_sizeRatio * 2.0;
  float nodeRadiusPixels = nodeRadiusGraphSpace * matrixScaleX * u_resolution.x / 2.0;

  // CSS-px inputs -> physical px, scaled by the zoom-dependent label ratio, so
  // the attachment stays glued to the label box exactly as the label scales.
  float zoomScale = u_zoomLabelSizeRatio;
  vec2 labelHalf = vec2(a_labelWidth, a_labelHeight) * 0.5 * zoomScale * u_pixelRatio;
  vec2 attachHalf = a_attachmentSize * 0.5 * zoomScale * u_pixelRatio;
  float gap = `).concat(mn.toFixed(1),` * zoomScale * u_pixelRatio;
  float labelMargin = u_labelMargin * zoomScale * u_pixelRatio;

  // Graph-aligned labels add the camera angle so the attachment orbits with the box.
  mat2 labelRotMat = rotate2D(a_labelAngle - labelRotation * u_cameraAngle);

  // Label box center relative to the node center (pre-rotation). The shape-aware
  // edge distance comes from the frame texture, so placement matches the label.
  vec2 boxCenter = vec2(0.0);
  if (a_positionMode < 4.0) {
    float labelStart = nodeRadiusPixels * edgeDist + labelMargin;
    float textHalf = a_textHeight * 0.5 * zoomScale * u_pixelRatio;
    boxCenter = labelBoxCenter(a_positionMode, labelStart, labelHalf, textHalf);
  }

  // Horizontal anchor of below/above attachments tracks the label position, so
  // the attachment hangs from the label edge nearest the node (or is centered
  // when the label itself is node-centered): right->left, left->right, else center.
  float anchorX = 0.0;
  if (a_positionMode < 0.5) anchorX = -labelHalf.x + attachHalf.x;       // right label
  else if (a_positionMode < 1.5) anchorX = labelHalf.x - attachHalf.x;   // left label

  // Attachment center relative to the box (pre-rotation, Y-down). This offset
  // depends only on the box, the gap and the attachment size \u2014 never the shape.
  vec2 attachCenter;
  if (a_attachmentPlacement < 0.5) {
    // below
    attachCenter = boxCenter + vec2(anchorX, labelHalf.y + gap + attachHalf.y);
  } else if (a_attachmentPlacement < 1.5) {
    // above
    attachCenter = boxCenter + vec2(anchorX, -(labelHalf.y + gap + attachHalf.y));
  } else if (a_attachmentPlacement < 2.5) {
    // left, top-aligned
    attachCenter = boxCenter + vec2(-(labelHalf.x + gap + attachHalf.x), -labelHalf.y + attachHalf.y);
  } else {
    // right, top-aligned
    attachCenter = boxCenter + vec2(labelHalf.x + gap + attachHalf.x, -labelHalf.y + attachHalf.y);
  }

  // Rotate the whole assembly by the label angle, around the node center.
  vec2 rotatedCenter = labelRotMat * attachCenter;
  vec2 cornerOffset = labelRotMat * (a_quadCorner * attachHalf);

  // Node center in screen px (Y-down).
  vec2 nodeScreen = vec2(
    (nodeClip.x + 1.0) * u_resolution.x,
    (1.0 - nodeClip.y) * u_resolution.y
  ) * 0.5;

  // Snap node center to the pixel grid so label/backdrop/attachment move as one.
  vec2 snapDelta = (round(nodeScreen) - nodeScreen) * u_labelPixelSnapping;

  // Snap the quad's top-left to integer pixels so atlas texels map 1:1.
  vec2 centerScreen = nodeScreen + rotatedCenter + snapDelta;
  vec2 topLeft = centerScreen - attachHalf;
  topLeft = mix(topLeft, round(topLeft), u_labelPixelSnapping);
  centerScreen = topLeft + attachHalf;

  vec2 vertexScreen = centerScreen + cornerOffset;
  gl_Position = vec4(
    vertexScreen.x * 2.0 / u_resolution.x - 1.0,
    1.0 - vertexScreen.y * 2.0 / u_resolution.y,
    0.0, 1.0
  );

  vec2 texOrigin = a_atlasRect.xy / u_atlasSize;
  vec2 texSize = a_atlasRect.zw / u_atlasSize;
  vec2 uv = (a_quadCorner + 1.0) / 2.0;
  v_texCoord = texOrigin + uv * texSize;
}
`);return e}var xn=`#version 300 es
precision highp float;

uniform sampler2D u_atlasTexture;

in vec2 v_texCoord;

layout(location = 0) out vec4 fragColor;
#ifdef PICKING_MODE
layout(location = 1) out vec4 pickColor;
#endif

void main() {
  // Canvas textures are premultiplied; output directly for (ONE, 1-SRC_ALPHA) blending
  vec4 color = texture(u_atlasTexture, v_texCoord);
  if (color.a < 0.01) discard;
  fragColor = color;
#ifdef PICKING_MODE
  pickColor = vec4(0.0); // Attachments are not pickable
#endif
}
`;function bn(e,n,t,a){var r,i,s=a.label,o=s===void 0?{}:s,l=(r=o.margin)!==null&&r!==void 0?r:je,_=(i=o.zoomToLabelSizeRatioFunction)!==null&&i!==void 0?i:function(){return 1},b=_n(),T=xn,S=(function(x){function m(){var f;q(this,m);for(var d=arguments.length,u=new Array(d),c=0;c<d;c++)u[c]=arguments[c];return f=$(this,m,M(u)),P(f,"totalCount",0),P(f,"bufferCapacity",0),f}return K(m,x),X(m,[{key:"getDefinition",value:function(){var d=WebGL2RenderingContext,u=d.FLOAT,c=d.TRIANGLE_STRIP;return{VERTICES:4,VERTEX_SHADER_SOURCE:b,FRAGMENT_SHADER_SOURCE:T,METHOD:c,UNIFORMS:["u_matrix","u_resolution","u_labelPixelSnapping","u_sizeRatio","u_correctionRatio","u_cameraAngle","u_pixelRatio","u_labelMargin","u_zoomLabelSizeRatio","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_nodeFrameTexture","u_nodeFrameTextureWidth","u_atlasTexture"],ATTRIBUTES:[{name:"a_nodeIndex",size:1,type:u},{name:"a_atlasRect",size:4,type:u},{name:"a_attachmentSize",size:2,type:u},{name:"a_positionMode",size:1,type:u},{name:"a_attachmentPlacement",size:1,type:u},{name:"a_labelWidth",size:1,type:u},{name:"a_labelHeight",size:1,type:u},{name:"a_textHeight",size:1,type:u},{name:"a_labelAngle",size:1,type:u}],CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:u}],CONSTANT_DATA:[[-1,-1],[1,-1],[-1,1],[1,1]]}}},{key:"processAttachment",value:function(d,u){var c=this.floats,v=d*this.STRIDE;c[v++]=u.nodeIndex,c[v++]=u.atlasX,c[v++]=u.atlasY,c[v++]=u.atlasW,c[v++]=u.atlasH,c[v++]=u.attachWidth,c[v++]=u.attachHeight,c[v++]=u.positionMode,c[v++]=u.attachmentPlacement,c[v++]=u.labelWidth,c[v++]=u.labelHeight,c[v++]=u.textHeight,c[v++]=u.labelAngle}},{key:"setUniforms",value:function(d,u){var c=u.gl,v=u.uniformLocations;c.uniformMatrix3fv(v.u_matrix,!1,d.matrix),c.uniform2f(v.u_resolution,d.width*d.pixelRatio,d.height*d.pixelRatio),c.uniform1f(v.u_labelPixelSnapping,d.labelPixelSnapping),c.uniform1f(v.u_sizeRatio,d.sizeRatio),c.uniform1f(v.u_correctionRatio,d.correctionRatio),c.uniform1f(v.u_cameraAngle,d.cameraAngle),c.uniform1f(v.u_pixelRatio,d.pixelRatio),c.uniform1f(v.u_labelMargin,m.labelMargin),c.uniform1f(v.u_zoomLabelSizeRatio,1/_(d.zoomRatio)),c.uniform1i(v.u_nodeDataTexture,d.nodeDataTextureUnit),c.uniform1i(v.u_nodeDataTextureWidth,d.nodeDataTextureWidth),c.uniform1f(v.u_minNodeSize,d.minNodeSize*d.sizeRatio),c.uniform1i(v.u_nodeFrameTexture,d.nodeFrameTextureUnit),c.uniform1i(v.u_nodeFrameTextureWidth,d.nodeFrameTextureWidth),c.uniform1i(v.u_atlasTexture,pn)}},{key:"reallocateAttachments",value:function(d){this.totalCount=d,d>this.bufferCapacity&&(this.bufferCapacity=Math.max(d,Math.ceil(this.bufferCapacity*1.5)||10),V(m,"reallocate",this,3)([this.bufferCapacity]))}},{key:"hasNothingToRender",value:function(){return this.totalCount===0}},{key:"drawWebGL",value:function(d,u){var c=u.gl;this.totalCount!==0&&c.drawArraysInstanced(d,0,this.VERTICES,this.totalCount)}}])})(ue);return P(S,"labelMargin",l),new S(e,n,t)}var re=5;function Ne(e,n){return[].concat(M(n),M(e.map(function(t){var a;return{attributes:(a=t.attributes)!==null&&a!==void 0?a:[]}})))}function fe(e,n){var t=Z(Ne(e,n)),a=new Set(e.flatMap(function(_){var b;return(b=_.attributes)!==null&&b!==void 0?b:[]}).map(function(_){return _.name.replace(/^a_/,"")})),r={},i={},s=O(a),o;try{for(s.s();!(o=s.n()).done;){var l=o.value;r[l]=t.offsets[l],i[l]=t.specs[l]}}catch(_){s.e(_)}finally{s.f()}return ae(ae({},t),{},{offsets:r,specs:i})}function Tn(e,n){var t=new Set(["u_matrix","u_sizeRatio","u_correctionRatio","u_cameraAngle","u_pickingPadding","u_nodeDataTexture","u_layerAttributeTexture"]),a=new Set,r=e.flatMap(function(x){return x.uniforms}).filter(function(x){return t.has(x.name)||a.has(x.name)?!1:(a.add(x.name),!0)}).map(function(x){return"uniform ".concat(x.type," ").concat(x.name,";")}).join(`
`),i=n.flatMap(function(x){return x.uniforms}).filter(function(x){return t.has(x.name)||a.has(x.name)?!1:(a.add(x.name),!0)}).map(function(x){return"uniform ".concat(x.type," ").concat(x.name,";")}).join(`
`),s=Ne(e,n),o=new Set,l=s.flatMap(function(x){return x.attributes}).filter(function(x){var m=x.name.replace(/^a_/,"");return o.has(m)?!1:(o.add(m),!0)}).map(function(x){var m=x.name.replace(/^a_/,""),f=x.size===1?"float":"vec".concat(x.size);return"out ".concat(f," v_").concat(m,";")}).join(`
`),_=de(Z(s),{varPrefix:"layer",baseTexelExpr:"nodeIdx * u_layerAttributeTexelsPerNode",textureWidthUniform:"u_layerAttributeTextureWidth",textureSamplerUniform:"u_layerAttributeTexture"}),b=_.fetchCode,T=_.varyingAssignments,S=`#version 300 es

// Standard node attributes (per instance) - minimal buffer usage
in float a_nodeIndex;  // Index into node data texture AND layer attribute texture
in vec4 a_id;          // Node ID for picking
in float a_opacity;    // Node opacity, applied once to the final fragment

// Constant attributes (per vertex, same for all instances)
in vec2 a_quadCorner;  // (-1,-1), (1,-1), (1,1), (-1,1) for quad corners

// Standard uniforms
uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
#ifdef PICKING_MODE
uniform float u_pickingPadding;
#endif
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;

// Layer attribute texture uniforms
uniform sampler2D u_layerAttributeTexture;
uniform int u_layerAttributeTextureWidth;
uniform int u_layerAttributeTexelsPerNode;

`.concat(r,`
`).concat(i,`

// Standard varyings
out vec2 v_uv;                    // Normalized coordinates [-1, 1]
out vec4 v_id;
out float v_opacity;
out float v_antialiasingWidth;    // Width for antialiasing in UV space
out float v_pixelSize;            // Node size in pixels (for pixel-mode borders)
out float v_pixelToUV;            // Conversion factor: multiply by this to convert screen pixels to UV units
out float v_shapeId;              // Shape ID for multi-shape programs

// Layer varyings
`).concat(l,`

// Node-data fetch helpers (geometry texel + rotation-flags texel)
`).concat(ne,`
`).concat(se,`

void main() {
  // Fetch node geometry: vec4(x, y, size, shapeId).
  int nodeIdx = int(a_nodeIndex);

  // Hidden nodes are flagged with a negative row by NodeProgram.process(). Push
  // the whole quad outside the clip volume: every vertex lands at the same
  // out-of-range position, so the primitive is fully clipped and rasterizes
  // nothing \u2014 neither to the frame buffer nor to the picking buffer.
  if (nodeIdx < 0) {
    gl_Position = vec4(2.0, 0.0, 0.0, 1.0);
    v_id = vec4(0.0);
    return;
  }

  vec4 nodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  vec2 a_position = nodeData.xy;
  float a_size = nodeData.z;
  v_shapeId = nodeData.w;  // Pass shape ID to fragment shader

  // Per-node rotation alignment: 0 = viewport (screen-upright), 1 = graph.
  float nodeRotation = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx).r;

`).concat(b,`

  // Calculate the actual size in pixels
  float size = a_size * u_correctionRatio / u_sizeRatio * 2.0;

  // In PICKING_MODE, inflate the quad by nodePickingPadding pixels on each side
  #ifdef PICKING_MODE
    float paddedSize = size + u_pickingPadding * u_correctionRatio;
    vec2 offset = a_quadCorner * paddedSize;
  #else
    vec2 offset = a_quadCorner * size;
  #endif
  // Counter-rotate the quad offset so viewport-aligned nodes stay upright as the
  // camera turns. Graph-aligned nodes (nodeRotation=1) skip it and turn with the
  // camera. The angle scales by (1 - nodeRotation) so both fall out of one path.
  {
    float ca = u_cameraAngle * (1.0 - nodeRotation);
    float c = cos(ca);
    float s = sin(ca);
    offset = mat2(c, s, -s, c) * offset;
  }
  vec2 position = a_position + offset;

  gl_Position = vec4(
    (u_matrix * vec3(position, 1)).xy,
    0,
    1
  );

  // In PICKING_MODE, UV is scaled beyond [-1, 1] to match the inflated quad
  #ifdef PICKING_MODE
    v_uv = a_quadCorner * (paddedSize / size);
  #else
    v_uv = a_quadCorner;
  #endif

  // Pass ID to fragment shader
  v_id = a_id;
  v_opacity = a_opacity;

  // Pass pixel size for layers that need pixel-mode calculations
  // Multiply by 2 because 'size' is half-width (offset from center), not full diameter
  v_pixelSize = size * 2.0;

  // Conversion factor from screen pixels to UV units
  // Same derivation as v_antialiasingWidth which represents ~1 pixel in UV space
  // P pixels in UV space = P * u_correctionRatio / size
  v_pixelToUV = u_correctionRatio / size;

  // We use an antialiasing width of 1px (so v_pixelToUV)
  v_antialiasingWidth = v_pixelToUV;

  // Pass layer attributes to fragment shader (fetched from texture)
`).concat(T,`
}
`);return S}function yn(e,n,t){var a=arguments.length>3&&arguments[3]!==void 0?arguments[3]:!0,r=n.map(function(m,f){var d="layer_".concat(m.name),u=[].concat(M(m.attributes.map(function(c){return"v_".concat(c.name.replace(/^a_/,""))})),M(m.uniforms.map(function(c){return c.name}))).join(", ");return"  // Layer ".concat(f+1,": ").concat(m.name,`
  color = blendOver(color, `).concat(d,"(").concat(u,"));")}).join(`

`),i=new Set(["u_correctionRatio"]),s=new Set,o=e.flatMap(function(m){return m.uniforms}).filter(function(m){return i.has(m.name)||s.has(m.name)?!1:(s.add(m.name),!0)}).map(function(m){return"uniform ".concat(m.type," ").concat(m.name,";")}).join(`
`),l=n.flatMap(function(m){return m.uniforms}).filter(function(m){return i.has(m.name)||s.has(m.name)?!1:(s.add(m.name),!0)}).map(function(m){return"uniform ".concat(m.type," ").concat(m.name,";")}).join(`
`),_=new Set,b=Ne(e,n).flatMap(function(m){return m.attributes}).filter(function(m){var f=m.name.replace(/^a_/,"");return _.has(f)?!1:(_.add(f),!0)}).map(function(m){var f=m.name.replace(/^a_/,""),d=m.size===1?"float":"vec".concat(m.size);return"in ".concat(d," v_").concat(f,";")}).join(`
`),T=Xe(e),S=nn(e,t),x=`#version 300 es
precision highp float;

// Standard varyings
in vec2 v_uv;
in vec4 v_id;
in float v_opacity;
in float v_antialiasingWidth;
in float v_pixelSize;
in float v_pixelToUV;
in float v_shapeId;  // Shape ID for multi-shape programs

// Standard uniforms (needed for some layer calculations like pixel-mode borders)
uniform float u_correctionRatio;
#ifdef PICKING_MODE
uniform float u_pickingPadding;
#endif

// Shape uniforms
`.concat(o,`

// Layer uniforms
`).concat(l,`

// Layer varyings
`).concat(b,`

// Fragment output (single target - picking handled via separate pass)
out vec4 fragColor;

// LayerContext struct - provides rendering context to all layers
struct LayerContext {
  float sdf;             // Signed distance from shape boundary (negative inside)
  vec2 uv;               // UV coordinates [-1, 1], center at (0,0)
  float shapeSize;       // Effective shape size (~diameter) in UV space (1.0 - aaWidth)
  float shapeHalfSize;   // Effective shape half size (~radius) in UV space
  float pixelSize;       // Node full size (~diameter) in screen pixels
  float aaWidth;         // Anti-aliasing width for smooth transitions
  float correctionRatio; // Scaling factor for consistent rendering across zoom levels
  float pixelToUV;       // Conversion factor: multiply screen pixels by this to get UV units
  float inradiusFactor;  // Ratio of inradius to circumradius (shape depth factor)
};

LayerContext context;  // Global instance, populated before layer calls

// Alpha "over" compositing for layer blending
vec4 blendOver(vec4 bg, vec4 fg) {
  float a = fg.a;
  return vec4(mix(bg.rgb, fg.rgb, a), bg.a + a * (1.0 - bg.a));
}

// SDF shape functions
`).concat(T,`

// Shape selector function (sets context.sdf and context.inradiusFactor)
`).concat(S,`

// Layer functions
`).concat(n.map(function(m){return m.glsl}).join(`

`),`

void main() {
  // 1. Setup LayerContext (available to all layer functions)
  context.shapeSize = 1.0 - v_antialiasingWidth;
  context.shapeHalfSize = context.shapeSize * 0.5;
  context.pixelSize = v_pixelSize;
  context.uv = v_uv;
  context.aaWidth = v_antialiasingWidth;
  context.correctionRatio = u_correctionRatio;
  context.pixelToUV = v_pixelToUV;

  // Query shape SDF based on shapeId (sets context.sdf and context.inradiusFactor)
  queryNodeSDF(int(v_shapeId), v_uv, context.shapeSize);

  // 2. Early discard for pixels fully outside the shape (with AA margin)
  // In PICKING_MODE, allow extra fragments up to the picking padding distance
  #ifdef PICKING_MODE
    if (context.sdf > u_pickingPadding * v_pixelToUV + context.aaWidth) discard;
  #else
    if (context.sdf > context.aaWidth) discard;
  #endif

  // 3. Apply layers sequentially with "over" compositing
  vec4 color = vec4(0.0);

`).concat(r,`

  #ifdef PICKING_MODE
    // Picking pass: output node ID for pixels within the picking area.
    if (context.sdf > u_pickingPadding * v_pixelToUV) discard;
    fragColor = v_id;
  #else
`).concat(a?`    // Visual pass: apply antialiasing at shape boundary, node opacity once
    // smoothstep provides smooth transition from opaque to transparent
    float alpha = smoothstep(context.aaWidth, -context.aaWidth, context.sdf) * v_opacity;`:`    // Visual pass: hard-edged (no anti-aliasing gradient) shape boundary, node opacity applied once
    float alpha = (context.sdf < 0.0 ? 1.0 : 0.0) * v_opacity;`,`
    // Mix with transparent to fade both color AND alpha together (avoids bright halo)
    fragColor = mix(vec4(0.0), color, alpha);
  #endif
}
`);return x}function Sn(e,n){var t=new Set;return t.add("u_matrix"),t.add("u_sizeRatio"),t.add("u_correctionRatio"),t.add("u_cameraAngle"),t.add("u_pickingPadding"),t.add("u_nodeDataTexture"),t.add("u_nodeDataTextureWidth"),t.add("u_minNodeSize"),t.add("u_layerAttributeTexture"),t.add("u_layerAttributeTextureWidth"),t.add("u_layerAttributeTexelsPerNode"),e.forEach(function(a){a.uniforms.forEach(function(r){return t.add(r.name)})}),n.forEach(function(a){a.uniforms.forEach(function(r){return t.add(r.name)})}),Array.from(t)}function Rn(e){var n=WebGL2RenderingContext,t=n.UNSIGNED_BYTE,a=n.FLOAT;return[{name:"a_nodeIndex",size:1,type:a},{name:"a_id",size:4,type:t,normalized:!0},{name:"a_opacity",size:1,type:a}]}function ht(e){var n=e.shapes,t=e.layers,a=e.shapeGlobalIds,r=e.antialias,i=r===void 0?!0:r;return{vertexShader:Tn(n,t),fragmentShader:yn(n,t,a,i),uniforms:Sn(n,t),attributes:Rn()}}function Lt(e,n,t){var a=fe(e,n),r=a.specs;return Object.keys(r).map(function(i){return"flat ".concat(t," ").concat(r[i].size===1?"float":"vec".concat(r[i].size)," v_").concat(i,";")}).join(`
`)}function An(e){var n,t,a=e.shapes,r=e.layers,i=e.shapeGlobalIds,s=de(fe(a,r),{varPrefix:"nodeAttr",baseTexelExpr:"nodeIdx * u_layerAttributeTexelsPerNode",textureWidthUniform:"u_layerAttributeTextureWidth",textureSamplerUniform:"u_layerAttributeTexture"}),o=a.length===1?"float inradiusFactor = ".concat(H((n=a[0].inradiusFactor)!==null&&n!==void 0?n:1),";"):"float inradiusFactor = ".concat(H((t=a[0].inradiusFactor)!==null&&t!==void 0?t:1),`;
  switch (int(shapeId)) {
`).concat(a.map(function(_,b){var T,S=i?i[b]:b;return"    case ".concat(S,": inradiusFactor = ").concat(H((T=_.inradiusFactor)!==null&&T!==void 0?T:1),"; break;")}).join(`
`),`
    default: break;
  }`),l=`#version 300 es

in float a_nodeIndex;
in float a_labelWidth;
in float a_labelHeight;
in float a_textHeight;
in float a_positionMode;
in float a_labelAngle;
in vec4 a_backdropColor;
in vec4 a_backdropShadowColor;
in float a_backdropShadowBlur;
in float a_backdropPadding;
in vec4 a_backdropBorderColor;
in vec4 a_backdropExtra; // [borderWidth, cornerRadius, labelPadding, area]
in vec2 a_labelBoxOffset;
in vec2 a_quadCorner;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
uniform vec2 u_resolution;
uniform float u_pixelRatio;
uniform float u_labelMargin;
uniform float u_zoomLabelSizeRatio;
uniform float u_labelPixelSnapping;
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_nodeFrameTexture;
uniform int u_nodeFrameTextureWidth;
uniform sampler2D u_layerAttributeTexture;
uniform int u_layerAttributeTextureWidth;
uniform int u_layerAttributeTexelsPerNode;

out vec2 v_uv;
out vec2 v_nodeCenter;
out float v_nodeRadius;
out vec2 v_labelCenter;
out vec2 v_labelHalfSize;
out float v_aaWidth;
out float v_shapeId;
out float v_nodeRotation;
out float v_labelAngle;
out vec4 v_backdropColor;
out vec4 v_backdropShadowColor;
out float v_backdropShadowBlur;
out float v_backdropPadding;
out vec4 v_backdropBorderColor;
out float v_backdropBorderWidth;
out float v_backdropCornerRadius;
out float v_backdropArea;
`.concat(Lt(a,r,"out"),`

`).concat(ne,`
`).concat(se,`
`).concat(ce,`

void main() {
  int nodeIdx = int(a_nodeIndex);
`).concat(s.fetchCode,`
`).concat(s.varyingAssignments,`

  // Node data: (x, y, size, shapeId). shapeId (global) is forwarded to the
  // fragment shader, which keeps the shape SDF for the outline.
  vec4 nodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  vec2 nodePosition = nodeData.xy;
  float nodeSize = nodeData.z;
  float shapeId = nodeData.w;

  // Per-node rotation alignment (0 = viewport, 1 = graph). nodeRotation drives
  // the fragment's shape outline; labelRotation turns the label box with camera.
  vec4 nodeFlags = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  float nodeRotation = nodeFlags.r;
  float labelRotation = nodeFlags.g;
  v_nodeRotation = nodeRotation;

  `).concat(Et,`
  // CSS pixel attributes are multiplied by u_pixelRatio to match nodeRadiusPixels,
  // which is already in physical pixels (nodeRadiusNDC * u_resolution.x / 2.0).
  float padding = a_backdropPadding * u_pixelRatio;
  float shadowBlur = a_backdropShadowBlur * u_pixelRatio;
  // Unpack a_backdropExtra: [borderWidth, cornerRadius, labelPadding, area]
  float borderWidth = a_backdropExtra.x * u_pixelRatio;
  float cornerRadius = a_backdropExtra.y * u_pixelRatio;
  float labelPad = a_backdropExtra.z * u_pixelRatio;
  float backdropArea = a_backdropExtra.w;
  // Use 2x shadowBlur so the Gaussian fully decays before the quad edge
  float totalExpansion = shadowBlur * 2.0 + borderWidth;
  float enlargedRadius = nodeRadiusPixels + padding;

  // Circumscribed radius for the quad bounds. Non-circular shapes reach past
  // their inradius out to their circumradius (= enlargedRadius / inradiusFactor),
  // in any direction once rotated. The axis-aligned quad must contain that, or
  // the fill/shadow gets clipped (square corners, triangle tip, etc.).
  `).concat(o,`
  float boundRadius = enlargedRadius / inradiusFactor;

  // Apply zoom-dependent label size scaling
  float zoomScale = u_zoomLabelSizeRatio;
  float labelW = a_labelWidth * zoomScale * u_pixelRatio;
  float labelH = a_labelHeight * zoomScale * u_pixelRatio;
  float labelMargin = u_labelMargin * zoomScale * u_pixelRatio;

  // Only apply labelPad when a label is actually present
  float effectiveLabelPad = labelW > 0.0 ? labelPad : 0.0;
  vec2 labelHalfSize = vec2(labelW * 0.5 + effectiveLabelPad, labelH * 0.5 + effectiveLabelPad);
  vec2 labelOffset = vec2(0.0);

  // Effective label angle: intrinsic angle plus the camera angle when the label
  // is graph-aligned, so the box orbits the node in lockstep with the frame-pass.
  float labelAngle = a_labelAngle - labelRotation * u_cameraAngle;
  float la_c = cos(labelAngle);
  float la_s = sin(labelAngle);
  mat2 labelRotMat = mat2(la_c, -la_s, la_s, la_c);

  vec3 nodeClip = u_matrix * vec3(nodePosition, 1.0);
  vec2 snapDelta = vec2(0.0);

  if (labelW > 0.0) {
    // labelW > 0.0 means this node's label is displayed, so the frame-pass wrote
    // its edge distance this frame.
    float edgeDistPixels = nodeRadiusPixels * readFrameTexel(u_nodeFrameTexture, u_nodeFrameTextureWidth, nodeIdx).r;
    // labelMargin matches the label shader's margin (gap from node edge to text)
    float labelStart = edgeDistPixels + labelMargin;
    // Above/below center on the actual glyph height, not the font line box, so
    // the box stays aligned with the rendered text (matches labelBoxCenter()).
    float textHalf = a_textHeight * zoomScale * u_pixelRatio * 0.5;

    // Snap node center to pixel grid so label/backdrop/attachment move as a unit
    vec2 nodeScreen = vec2(
      (nodeClip.x + 1.0) * u_resolution.x,
      (1.0 - nodeClip.y) * u_resolution.y
    ) * 0.5;
    snapDelta = (round(nodeScreen) - nodeScreen) * u_labelPixelSnapping;

    if (a_positionMode < 0.5) {
      // Right: box spans from node center to text end + padding
      float boxRightEdge = labelStart + labelW + labelPad;
      labelOffset = vec2(boxRightEdge * 0.5, 0.0);
      labelHalfSize.x = boxRightEdge * 0.5;
    } else if (a_positionMode < 1.5) {
      // Left: mirror of right
      float boxLeftEdge = labelStart + labelW + labelPad;
      labelOffset = vec2(-boxLeftEdge * 0.5, 0.0);
      labelHalfSize.x = boxLeftEdge * 0.5;
    } else if (a_positionMode < 2.5) {
      // Above: text bottom at labelStart, centered horizontally
      labelOffset = vec2(0.0, -(labelStart + textHalf));
    } else if (a_positionMode < 3.5) {
      // Below: text top at labelStart, centered horizontally
      labelOffset = vec2(0.0, labelStart + textHalf);
    }
    // over (>=4): labelOffset stays (0,0) \u2014 text centered on the node.

    // The attachment-cover shift is in label space (like the attachment itself),
    // so rotate it together with the position offset \u2014 otherwise the box drifts
    // off the attachment as the label angle grows.
    labelOffset = labelRotMat * (labelOffset + a_labelBoxOffset * zoomScale * u_pixelRatio);
  }

  // For node-only mode, zero out label dimensions
  if (backdropArea > 0.5 && backdropArea < 1.5) {
    labelHalfSize = vec2(0.0);
    labelOffset = vec2(0.0);
  }

  vec2 minBound, maxBound;

  bool hasLabelBounds = labelW > 0.0 && (backdropArea > 1.5 || backdropArea < 0.5);

  if (hasLabelBounds) {
    // Union with label bounds (area=both) or label-only bounds (area=label)
    vec2 labelMin, labelMax;

    if (a_labelAngle != 0.0) {
      vec2 corner1 = labelOffset + labelRotMat * vec2(-labelHalfSize.x, -labelHalfSize.y);
      vec2 corner2 = labelOffset + labelRotMat * vec2(labelHalfSize.x, -labelHalfSize.y);
      vec2 corner3 = labelOffset + labelRotMat * vec2(labelHalfSize.x, labelHalfSize.y);
      vec2 corner4 = labelOffset + labelRotMat * vec2(-labelHalfSize.x, labelHalfSize.y);
      labelMin = min(min(corner1, corner2), min(corner3, corner4));
      labelMax = max(max(corner1, corner2), max(corner3, corner4));
    } else {
      labelMin = labelOffset - labelHalfSize;
      labelMax = labelOffset + labelHalfSize;
    }

    if (backdropArea > 1.5) {
      // Label-only: bounds from label rect only
      minBound = labelMin - totalExpansion;
      maxBound = labelMax + totalExpansion;
    } else {
      // Both: union of node + label
      minBound = min(-vec2(boundRadius), labelMin) - totalExpansion;
      maxBound = max(vec2(boundRadius), labelMax) + totalExpansion;
    }
  } else {
    // Node-only or no visible label
    float totalRadius = boundRadius + totalExpansion;
    minBound = -vec2(totalRadius);
    maxBound = vec2(totalRadius);
  }

  vec2 quadSize = maxBound - minBound;
  vec2 quadCenter = (minBound + maxBound) * 0.5;

  vec2 localPos = quadCenter + a_quadCorner * quadSize * 0.5 + snapDelta;
  vec2 ndcOffset = localPos * 2.0 / u_resolution;
  ndcOffset.y = -ndcOffset.y;

  gl_Position = vec4(nodeClip.xy + ndcOffset, 0.0, 1.0);

  v_uv = localPos;
  v_nodeCenter = vec2(0.0);
  v_nodeRadius = nodeRadiusPixels;
  v_labelCenter = labelOffset;
  v_labelHalfSize = labelHalfSize;
  v_aaWidth = 1.0;
  v_shapeId = shapeId;
  v_labelAngle = labelAngle;
  v_backdropColor = a_backdropColor;
  v_backdropShadowColor = a_backdropShadowColor;
  v_backdropShadowBlur = a_backdropShadowBlur;
  v_backdropPadding = a_backdropPadding;
  v_backdropBorderColor = a_backdropBorderColor;
  v_backdropBorderWidth = borderWidth;
  v_backdropCornerRadius = cornerRadius;
  v_backdropArea = backdropArea;
}
`);return l}function En(e){var n=e.shapes,t=e.layers,a=e.shapeGlobalIds,r=Xe(n),i=ye(n).map(function(S){return"uniform ".concat(S.type," ").concat(S.name,";")}).join(`
`),s=function(x){return Le(x,"nodeUV","1.0")},o;if(n.length===1)o="float nodeSdfNormalized = ".concat(s(n[0]),";");else{var l=n.map(function(S,x){var m=a?a[x]:x;return"    case ".concat(m,": nodeSdfNormalized = ").concat(s(S),"; break;")}).join(`
`),_=s(n[0]);o=`float nodeSdfNormalized;
  int shapeId = int(v_shapeId);
  switch (shapeId) {
`.concat(l,`
    default: nodeSdfNormalized = `).concat(_,`;
  }`)}var b=`float effectiveRadius = max(enlargedRadius - cornerRadius, 0.01);
  float ca = u_cameraAngle * v_nodeRotation;
  float ca_c = cos(ca);
  float ca_s = sin(ca);
  vec2 rotatedScreenUV = mat2(ca_c, -ca_s, ca_s, ca_c) * screenUV;
  vec2 nodeUV = vec2(rotatedScreenUV.x, -rotatedScreenUV.y) / effectiveRadius;`,T=`#version 300 es
precision highp float;

in vec2 v_uv;
in vec2 v_nodeCenter;
in float v_nodeRadius;
in vec2 v_labelCenter;
in vec2 v_labelHalfSize;
in float v_aaWidth;
in float v_shapeId;
in float v_nodeRotation;
in float v_labelAngle;
in vec4 v_backdropColor;
in vec4 v_backdropShadowColor;
in float v_backdropShadowBlur;
in float v_backdropPadding;
in vec4 v_backdropBorderColor;
in float v_backdropBorderWidth;
in float v_backdropCornerRadius;
in float v_backdropArea;
`.concat(Lt(n,t,"in"),`

uniform float u_cameraAngle;
`).concat(i,`

layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragPicking;

`).concat(r,`
`).concat(rn,`
`).concat(on,`
`).concat(ln,`
`).concat(sn,`

void main() {
  vec4 backdropColor = v_backdropColor;
  vec4 shadowColor = v_backdropShadowColor;
  float shadowBlur = v_backdropShadowBlur;
  float padding = v_backdropPadding;
  vec4 borderColor = v_backdropBorderColor;
  float borderWidth = v_backdropBorderWidth;
  float cornerRadius = v_backdropCornerRadius;

  float enlargedRadius = v_nodeRadius + padding;
  vec2 screenUV = v_uv - v_nodeCenter;
  `).concat(b,`

  // Query the correct shape SDF based on shapeId
  `).concat(o,`
  float nodeSdfPixels = nodeSdfNormalized * effectiveRadius - cornerRadius;

  // Label SDF with optional corner radius and rotation
  float labelSdfPixels;
  if (v_labelHalfSize.x > 0.0) {
    vec2 labelP = v_uv - v_labelCenter;
    labelSdfPixels = sdfRoundedRotatedBox(labelP, v_labelHalfSize, v_labelAngle, cornerRadius);
  } else {
    labelSdfPixels = 10000.0;
  }

  // Select area: 0=both, 1=node, 2=label
  float combinedSdf;
  if (v_backdropArea > 1.5) {
    combinedSdf = labelSdfPixels;
  } else if (v_backdropArea > 0.5) {
    combinedSdf = nodeSdfPixels;
  } else {
    combinedSdf = min(nodeSdfPixels, labelSdfPixels);
  }

  // Fill + border composite
  float outerEdge = smoothstep(v_aaWidth, -v_aaWidth, combinedSdf);
  vec4 background;
  if (borderWidth > 0.5) {
    float innerEdge = smoothstep(v_aaWidth, -v_aaWidth, combinedSdf + borderWidth);
    float fillAlpha = innerEdge * backdropColor.a;
    vec4 fill = vec4(backdropColor.rgb * fillAlpha, fillAlpha);
    float borderAlpha = (outerEdge - innerEdge) * borderColor.a;
    vec4 border = vec4(borderColor.rgb * borderAlpha, borderAlpha);
    background = fill + border * (1.0 - fill.a);
  } else {
    float fillAlpha = outerEdge * backdropColor.a;
    background = vec4(backdropColor.rgb * fillAlpha, fillAlpha);
  }

  // Gaussian-like shadow falloff (mimics canvas shadowBlur)
  vec4 shadow = vec4(0.0);
  float sigma = shadowBlur / 2.5;
  if (sigma > 0.001) {
    float shadowDist = max(0.0, combinedSdf);
    float shadowAlpha = exp(-(shadowDist * shadowDist) / (2.0 * sigma * sigma)) * shadowColor.a;
    shadow = vec4(shadowColor.rgb * shadowAlpha, shadowAlpha);
  }

  fragColor = background + shadow * (1.0 - background.a);
  fragPicking = vec4(0.0);
}
`);return T}function Dn(e){var n=["u_matrix","u_sizeRatio","u_correctionRatio","u_cameraAngle","u_resolution","u_pixelRatio","u_labelMargin","u_zoomLabelSizeRatio","u_labelPixelSnapping","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_nodeFrameTexture","u_nodeFrameTextureWidth","u_layerAttributeTexture","u_layerAttributeTextureWidth","u_layerAttributeTexelsPerNode"],t=O(ye(e)),a;try{for(t.s();!(a=t.n()).done;){var r=a.value;n.includes(r.name)||n.push(r.name)}}catch(i){t.e(i)}finally{t.f()}return n}function Cn(e){return{vertexShader:An(e),fragmentShader:En(e),uniforms:Dn(e.shapes)}}function Pn(e,n,t,a){var r,i,s=a.label,o=s===void 0?{}:s,l=a.shapes,_=a.layers,b=a.getAttributeTexture,T=a.shapeGlobalIds;if(l.length===0)throw new Error("createBackdropProgram: at least one shape must be provided in 'shapes'");var S=(r=o.margin)!==null&&r!==void 0?r:5,x=(i=o.zoomToLabelSizeRatioFunction)!==null&&i!==void 0?i:function(){return 1},m={shapes:l,layers:_,shapeGlobalIds:T},f=Cn(m),d=(function(u){function c(){var v;q(this,c);for(var p=arguments.length,h=new Array(p),g=0;g<p;g++)h[g]=arguments[g];return v=$(this,c,M(h)),P(v,"totalBackdropCount",0),P(v,"bufferCapacity",0),v}return K(c,u),X(c,[{key:"getDefinition",value:function(){var p=WebGL2RenderingContext,h=p.FLOAT,g=p.TRIANGLE_STRIP;return{VERTICES:4,VERTEX_SHADER_SOURCE:f.vertexShader,FRAGMENT_SHADER_SOURCE:f.fragmentShader,METHOD:g,UNIFORMS:f.uniforms,ATTRIBUTES:[{name:"a_nodeIndex",size:1,type:h},{name:"a_labelWidth",size:1,type:h},{name:"a_labelHeight",size:1,type:h},{name:"a_textHeight",size:1,type:h},{name:"a_positionMode",size:1,type:h},{name:"a_labelAngle",size:1,type:h},{name:"a_backdropColor",size:4,type:h},{name:"a_backdropShadowColor",size:4,type:h},{name:"a_backdropShadowBlur",size:1,type:h},{name:"a_backdropPadding",size:1,type:h},{name:"a_backdropBorderColor",size:4,type:h},{name:"a_backdropExtra",size:4,type:h},{name:"a_labelBoxOffset",size:2,type:h}],CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:h}],CONSTANT_DATA:[[-1,-1],[1,-1],[-1,1],[1,1]]}}},{key:"processBackdrop",value:function(p,h){var g=this.floats,E=this.STRIDE,R=p*E;g[R++]=h.nodeIndex,g[R++]=h.labelWidth,g[R++]=h.labelHeight,g[R++]=h.textHeight,g[R++]=At[h.position],g[R++]=h.labelAngle,g[R++]=h.backdropColor[0],g[R++]=h.backdropColor[1],g[R++]=h.backdropColor[2],g[R++]=h.backdropColor[3],g[R++]=h.backdropShadowColor[0],g[R++]=h.backdropShadowColor[1],g[R++]=h.backdropShadowColor[2],g[R++]=h.backdropShadowColor[3],g[R++]=h.backdropShadowBlur,g[R++]=h.backdropPadding,g[R++]=h.backdropBorderColor[0],g[R++]=h.backdropBorderColor[1],g[R++]=h.backdropBorderColor[2],g[R++]=h.backdropBorderColor[3],g[R++]=h.backdropBorderWidth,g[R++]=h.backdropCornerRadius,g[R++]=h.backdropLabelPadding,g[R++]=h.backdropArea,g[R++]=h.labelBoxOffset[0],g[R++]=h.labelBoxOffset[1]}},{key:"setUniforms",value:function(p,h){var g=h.gl,E=h.uniformLocations;g.uniformMatrix3fv(E.u_matrix,!1,p.matrix),g.uniform1f(E.u_sizeRatio,p.sizeRatio),g.uniform1f(E.u_correctionRatio,p.correctionRatio),g.uniform1f(E.u_cameraAngle,p.cameraAngle),g.uniform2f(E.u_resolution,p.width*p.pixelRatio,p.height*p.pixelRatio),g.uniform1f(E.u_pixelRatio,p.pixelRatio),g.uniform1f(E.u_labelMargin,c.labelMargin),g.uniform1f(E.u_zoomLabelSizeRatio,1/x(p.zoomRatio)),g.uniform1f(E.u_labelPixelSnapping,p.labelPixelSnapping),g.uniform1i(E.u_nodeDataTexture,p.nodeDataTextureUnit),g.uniform1i(E.u_nodeDataTextureWidth,p.nodeDataTextureWidth),g.uniform1f(E.u_minNodeSize,p.minNodeSize*p.sizeRatio),g.uniform1i(E.u_nodeFrameTexture,p.nodeFrameTextureUnit),g.uniform1i(E.u_nodeFrameTextureWidth,p.nodeFrameTextureWidth);var R=b();E.u_layerAttributeTexture&&R&&(R.bind(re),g.uniform1i(E.u_layerAttributeTexture,re),g.uniform1i(E.u_layerAttributeTextureWidth,R.getTextureWidth()),g.uniform1i(E.u_layerAttributeTexelsPerNode,R.getTexelsPerItem()));var z=O(ye(l)),A;try{for(z.s();!(A=z.n()).done;){var I=A.value;this.setTypedUniform(I,h)}}catch(y){z.e(y)}finally{z.f()}}},{key:"hasNothingToRender",value:function(){return this.totalBackdropCount===0}},{key:"drawWebGL",value:function(p,h){var g=h.gl;this.totalBackdropCount!==0&&(this.isInstanced?g.drawArraysInstanced(p,0,this.VERTICES,this.totalBackdropCount):g.drawArrays(p,0,this.totalBackdropCount*this.VERTICES))}},{key:"reallocate",value:function(p){this.totalBackdropCount=p,p>this.bufferCapacity&&(this.bufferCapacity=Math.max(p,Math.ceil(this.bufferCapacity*1.5)||10),V(c,"reallocate",this,3)([this.bufferCapacity]))}}])})(ue);return P(d,"labelMargin",S),new d(e,n,t)}var It=(function(e){function n(){var t;q(this,n);for(var a=arguments.length,r=new Array(a),i=0;i<a;i++)r[i]=arguments[i];return t=$(this,n,M(r)),P(t,"totalCharacterCount",0),P(t,"bufferCapacity",0),t}return K(n,e),X(n,[{key:"processLabel",value:function(a,r,i){if(i.hidden||!i.text)return 0;for(var s=i.text,o=s.length,l=0;l<o;l++){var _=s[l];this.processCharacter(r+l,i,_,l)}return o}},{key:"hasNothingToRender",value:function(){return this.totalCharacterCount===0}},{key:"drawWebGL",value:function(a,r){var i=r.gl;this.totalCharacterCount!==0&&(this.isInstanced?i.drawArraysInstanced(a,0,this.VERTICES,this.totalCharacterCount):i.drawArrays(a,0,this.totalCharacterCount*this.VERTICES))}},{key:"reallocate",value:function(a){this.totalCharacterCount=a,a>this.bufferCapacity&&(this.bufferCapacity=Math.max(a,Math.ceil(this.bufferCapacity*1.5)||1e3),V(n,"reallocate",this,3)([this.bufferCapacity]))}}])})(ue);function Ln(){var e=`#version 300 es

in float a_nodeIndex;
in vec4 a_id;
in vec4 a_color;
in float a_labelWidth;
in float a_labelHeight;
in float a_textHeight;
in float a_positionMode;
in float a_labelAngle;
in float a_padding;
in vec2 a_quadCorner;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
uniform vec2 u_resolution;
uniform float u_pixelRatio;
uniform float u_labelMargin;
uniform float u_zoomLabelSizeRatio;
uniform float u_labelPixelSnapping;
uniform float u_pickingPadding;
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_nodeFrameTexture;
uniform int u_nodeFrameTextureWidth;

out vec4 v_id;
out vec4 v_color;

`.concat(ne,`
`).concat(se,`
`).concat(ce,`
`).concat(Ct,`

void main() {
  int nodeIdx = int(a_nodeIndex);

  // Node data: (x, y, size, shapeId).
  vec4 nodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  vec2 nodePosition = nodeData.xy;
  float nodeSize = nodeData.z;

  // Shape-aware edge distance, read once from the shared frame texture.
  float edgeDist = readFrameTexel(u_nodeFrameTexture, u_nodeFrameTextureWidth, nodeIdx).r;

  // Per-node label rotation alignment: 0 = viewport, 1 = label turns with camera.
  float labelRotation = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx).g;

  `).concat(Et,`

  float zoomScale = u_zoomLabelSizeRatio;
  float labelW = a_labelWidth * zoomScale * u_pixelRatio;
  float labelH = a_labelHeight * zoomScale * u_pixelRatio;
  float labelMargin = u_labelMargin * zoomScale * u_pixelRatio;
#ifdef PICKING_MODE
  float padding = u_pickingPadding * u_pixelRatio;
#else
  float padding = a_padding * u_pixelRatio;
#endif

  if (labelW <= 0.0) {
    gl_Position = vec4(2.0, 0.0, 0.0, 1.0);
    v_id = vec4(0.0);
    v_color = vec4(0.0);
    return;
  }

  vec2 labelHalfSize = vec2(labelW * 0.5 + padding, labelH * 0.5 + padding);
  vec2 labelOffset = vec2(0.0);

  // Graph-aligned labels add the camera angle so the rect orbits with the text.
  float labelAngle = a_labelAngle - labelRotation * u_cameraAngle;
  float la_c = cos(labelAngle);
  float la_s = sin(labelAngle);
  mat2 labelRotMat = mat2(la_c, -la_s, la_s, la_c);

  vec3 nodeClip = u_matrix * vec3(nodePosition, 1.0);
  vec2 nodeScreen = vec2(
    (nodeClip.x + 1.0) * u_resolution.x,
    (1.0 - nodeClip.y) * u_resolution.y
  ) * 0.5;
  vec2 snapDelta = (round(nodeScreen) - nodeScreen) * u_labelPixelSnapping;

  if (a_positionMode < 4.0) {
    float labelStart = nodeRadiusPixels * edgeDist + labelMargin;
    float textHalf = a_textHeight * zoomScale * u_pixelRatio * 0.5;
    // Box center uses the text half-size; the padding expands the quad below.
    labelOffset = labelRotMat * labelBoxCenter(a_positionMode, labelStart, vec2(labelW * 0.5, labelH * 0.5), textHalf);
  }

  // Rotate the rect with the label so it stays aligned with the (rotated) text.
  vec2 localPos = labelOffset + labelRotMat * (a_quadCorner * labelHalfSize);
  vec2 ndcOffset = (localPos + snapDelta) * 2.0 / u_resolution;
  ndcOffset.y = -ndcOffset.y;

  gl_Position = vec4(nodeClip.xy + ndcOffset, 0.0, 1.0);
  v_id = a_id;
  v_color = a_color;
}
`);return e}var In=`#version 300 es
precision highp float;

in vec4 v_id;
in vec4 v_color;

out vec4 fragColor;

void main() {
  #ifdef PICKING_MODE
    fragColor = v_id;
  #else
    if (v_color.a <= 0.0) discard;
    // v_color is non-premultiplied RGBA (0-1); convert to premultiplied for blending
    fragColor = vec4(v_color.rgb * v_color.a, v_color.a);
  #endif
}
`;function zn(e,n,t,a){var r,i,s=a.label,o=s===void 0?{}:s,l=(r=o.margin)!==null&&r!==void 0?r:je,_=(i=o.zoomToLabelSizeRatioFunction)!==null&&i!==void 0?i:function(){return 1},b=Ln(),T=(function(S){function x(){var m;q(this,x);for(var f=arguments.length,d=new Array(f),u=0;u<f;u++)d[u]=arguments[u];return m=$(this,x,M(d)),P(m,"totalCount",0),P(m,"bufferCapacity",0),m}return K(x,S),X(x,[{key:"getDefinition",value:function(){var f=WebGL2RenderingContext,d=f.FLOAT,u=f.UNSIGNED_BYTE,c=f.TRIANGLE_STRIP;return{VERTICES:4,VERTEX_SHADER_SOURCE:b,FRAGMENT_SHADER_SOURCE:In,METHOD:c,UNIFORMS:["u_matrix","u_sizeRatio","u_correctionRatio","u_cameraAngle","u_resolution","u_pixelRatio","u_labelMargin","u_zoomLabelSizeRatio","u_labelPixelSnapping","u_pickingPadding","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_nodeFrameTexture","u_nodeFrameTextureWidth"],ATTRIBUTES:[{name:"a_nodeIndex",size:1,type:d},{name:"a_id",size:4,type:u,normalized:!0},{name:"a_color",size:4,type:u,normalized:!0},{name:"a_labelWidth",size:1,type:d},{name:"a_labelHeight",size:1,type:d},{name:"a_textHeight",size:1,type:d},{name:"a_positionMode",size:1,type:d},{name:"a_labelAngle",size:1,type:d},{name:"a_padding",size:1,type:d}],CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:d}],CONSTANT_DATA:[[-1,-1],[1,-1],[-1,1],[1,1]]}}},{key:"processLabelBackground",value:function(f,d){var u=this.floats,c=this.ints,v=f*this.STRIDE;u[v++]=d.nodeIndex,c[v++]=d.id,u[v++]=d.color,u[v++]=d.labelWidth,u[v++]=d.labelHeight,u[v++]=d.textHeight,u[v++]=d.positionMode,u[v++]=d.labelAngle,u[v++]=d.padding}},{key:"setUniforms",value:function(f,d){var u=d.gl,c=d.uniformLocations;u.uniformMatrix3fv(c.u_matrix,!1,f.matrix),u.uniform1f(c.u_sizeRatio,f.sizeRatio),u.uniform1f(c.u_correctionRatio,f.correctionRatio),u.uniform1f(c.u_cameraAngle,f.cameraAngle),u.uniform2f(c.u_resolution,f.width*f.pixelRatio,f.height*f.pixelRatio),u.uniform1f(c.u_pixelRatio,f.pixelRatio),u.uniform1f(c.u_labelMargin,x.labelMargin),u.uniform1f(c.u_zoomLabelSizeRatio,1/_(f.zoomRatio)),u.uniform1f(c.u_labelPixelSnapping,f.labelPixelSnapping),u.uniform1f(c.u_pickingPadding,f.labelPickingPadding),u.uniform1i(c.u_nodeDataTexture,f.nodeDataTextureUnit),u.uniform1i(c.u_nodeDataTextureWidth,f.nodeDataTextureWidth),u.uniform1f(c.u_minNodeSize,f.minNodeSize*f.sizeRatio),u.uniform1i(c.u_nodeFrameTexture,f.nodeFrameTextureUnit),u.uniform1i(c.u_nodeFrameTextureWidth,f.nodeFrameTextureWidth)}},{key:"hasNothingToRender",value:function(){return this.totalCount===0}},{key:"drawWebGL",value:function(f,d){var u=d.gl;this.totalCount!==0&&u.drawArraysInstanced(u.TRIANGLE_STRIP,0,this.VERTICES,this.totalCount)}},{key:"reallocate",value:function(f){this.totalCount=f,f>this.bufferCapacity&&(this.bufferCapacity=Math.max(f,Math.ceil(this.bufferCapacity*1.5)||10),V(x,"reallocate",this,3)([this.bufferCapacity]))}}])})(ue);return P(T,"labelMargin",l),new T(e,n,t)}var J={fontSize:64,buffer:8,radius:24,cutoff:.25,maxTextureSize:2048,debounceTimeout:100},pe=2,xe=1e20;function Fn(e,n,t,a,r){var i=e+r*4,s=document.createElement("canvas");s.width=i,s.height=i;var o=s.getContext("2d",{willReadFrequently:!0});return o.font="".concat(a," ").concat(t," ").concat(e,"px ").concat(n),o.textBaseline="alphabetic",o.textAlign="left",o.fillStyle="black",{ctx:o,canvasSize:i,gridOuter:new Float64Array(i*i),gridInner:new Float64Array(i*i),f:new Float64Array(i),z:new Float64Array(i+1),v:new Uint16Array(i)}}function Nn(e,n,t,a,r){var i=e.ctx,s=e.canvasSize,o=i.measureText(n),l=o.width,_=o.actualBoundingBoxAscent,b=o.actualBoundingBoxDescent,T=o.actualBoundingBoxLeft,S=o.actualBoundingBoxRight,x=Math.ceil(_),m=Math.ceil(T),f=Math.max(0,Math.min(s-t,Math.ceil(T)+Math.ceil(S))),d=Math.min(s-t,x+Math.ceil(b)),u=f+2*t,c=d+2*t,v=Math.max(u*c,0),p=new Uint8ClampedArray(v),h={data:p,width:u,height:c,glyphWidth:f,glyphHeight:d,glyphTop:x,glyphLeft:m,glyphAdvance:l};if(f===0||d===0)return h;var g=e.gridInner,E=e.gridOuter;i.clearRect(t,t,f,d),i.fillText(n,t+m,t+x);var R=i.getImageData(t,t,f,d);E.fill(xe,0,v),g.fill(0,0,v);for(var z=0;z<d;z++)for(var A=0;A<f;A++){var I=R.data[4*(z*f+A)+3]/255;if(I!==0){var y=(z+t)*u+A+t;if(I===1)E[y]=0,g[y]=xe;else{var N=.5-I;E[y]=N>0?N*N:0,g[y]=N<0?N*N:0}}}gt(E,0,0,u,c,u,e.f,e.v,e.z),gt(g,t,t,f,d,u,e.f,e.v,e.z);for(var D=0;D<v;D++){var C=Math.sqrt(E[D])-Math.sqrt(g[D]);p[D]=Math.round(255-255*(C/a+r))}return h}function gt(e,n,t,a,r,i,s,o,l){for(var _=n;_<n+a;_++)vt(e,t*i+_,i,r,s,o,l);for(var b=t;b<t+r;b++)vt(e,b*i+n,1,a,s,o,l)}function vt(e,n,t,a,r,i,s){i[0]=0,s[0]=-xe,s[1]=xe,r[0]=e[n];for(var o=1,l=0,_=0;o<a;o++){r[o]=e[n+o*t];var b=o*o;do{var T=i[l];_=(r[o]-r[T]+b-T*T)/(o-T)/2}while(_<=s[l]&&--l>-1);l++,i[l]=o,s[l]=_,s[l+1]=xe}for(var S=0,x=0;S<a;S++){for(;s[x+1]<S;)x++;var m=i[x],f=S-m;e[n+S*t]=r[m]+f*f}}var Te=(function(e){function n(){var t,a=arguments.length>0&&arguments[0]!==void 0?arguments[0]:{};return q(this,n),t=$(this,n),P(t,"fonts",new Map),P(t,"textures",[]),P(t,"cursor",{x:0,y:0,rowHeight:0,atlasIndex:0}),P(t,"pendingGlyphs",[]),P(t,"debounceTimer",null),t.options=ae(ae({},J),a),t.canvas=document.createElement("canvas"),t.canvas.width=t.options.maxTextureSize,t.canvas.height=t.options.maxTextureSize,t.ctx=t.canvas.getContext("2d",{willReadFrequently:!0}),t.measureCanvas=document.createElement("canvas"),t.measureCtx=t.measureCanvas.getContext("2d"),t.textures.push(t.ctx.getImageData(0,0,1,1)),t}return K(n,e),X(n,[{key:"getFontKey",value:function(a){return"".concat(a.family,"-").concat(a.weight,"-").concat(a.style)}},{key:"registerFont",value:function(a){var r=this.getFontKey(a);if(this.fonts.has(r))return r;var i=Fn(this.options.fontSize,a.family,a.weight,a.style,this.options.buffer);return this.fonts.set(r,{descriptor:a,generator:i,glyphs:new Map}),r}},{key:"ensureGlyphs",value:function(a,r){var i=this.fonts.get(r);if(!i)throw new Error('Font "'.concat(r,'" is not registered. Call registerFont() first.'));var s=!1,o=O(a),l;try{for(o.s();!(l=o.n()).done;){var _=l.value,b=_.codePointAt(0);b!==void 0&&(i.glyphs.has(b)||(this.pendingGlyphs.push({fontKey:r,charCode:b}),s=!0))}}catch(T){o.e(T)}finally{o.f()}s&&this.scheduleTextureGeneration()}},{key:"measureText",value:function(a,r){var i=this.fonts.get(r);if(!i)throw new Error('Font "'.concat(r,'" is not registered.'));var s=i.descriptor,o=s.family,l=s.weight,_=s.style;return this.measureCtx.font="".concat(_," ").concat(l," ").concat(this.options.fontSize,"px ").concat(o),this.measureCtx.measureText(a).width}},{key:"getGlyph",value:function(a,r){var i=this.fonts.get(r);if(i)return i.glyphs.get(a)}},{key:"getTextures",value:function(){return this.textures}},{key:"getFontCount",value:function(){return this.fonts.size}},{key:"getGlyphCount",value:function(){var a=0,r=O(this.fonts.values()),i;try{for(r.s();!(i=r.n()).done;){var s=i.value;a+=s.glyphs.size}}catch(o){r.e(o)}finally{r.f()}return a}},{key:"hasPendingGlyphs",value:function(){return this.pendingGlyphs.length>0}},{key:"flush",value:function(){this.debounceTimer&&(clearTimeout(this.debounceTimer),this.debounceTimer=null),this.generateTextures()}},{key:"destroy",value:function(){this.debounceTimer&&clearTimeout(this.debounceTimer),this.fonts.clear(),this.textures=[],this.pendingGlyphs=[],this.removeAllListeners()}},{key:"scheduleTextureGeneration",value:function(){var a=this;this.debounceTimer===null&&(this.options.debounceTimeout===null?this.generateTextures():this.debounceTimer=setTimeout(function(){a.debounceTimer=null,a.generateTextures()},this.options.debounceTimeout))}},{key:"generateTextures",value:function(){if(this.pendingGlyphs.length!==0){var a=this.options,r=a.maxTextureSize,i=a.buffer,s=a.radius,o=a.cutoff,l=O(this.pendingGlyphs),_;try{for(l.s();!(_=l.n()).done;){var b=_.value,T=b.fontKey,S=b.charCode,x=this.fonts.get(T);if(!(!x||x.glyphs.has(S))){var m=String.fromCodePoint(S),f=Nn(x.generator,m,i,s,o),d=f.width,u=f.height;this.cursor.x+d+pe>r&&(this.cursor.x=0,this.cursor.y+=this.cursor.rowHeight+pe,this.cursor.rowHeight=0),this.cursor.y+u+pe>r&&(this.finalizeCurrentTexture(),this.cursor={x:0,y:0,rowHeight:0,atlasIndex:this.cursor.atlasIndex+1},this.ctx.clearRect(0,0,r,r));for(var c=f.data,v=new Uint8ClampedArray(d*u*4),p=0;p<c.length;p++){var h=p*4;v[h]=255,v[h+1]=255,v[h+2]=255,v[h+3]=c[p]}var g=new ImageData(v,d,u);this.ctx.putImageData(g,this.cursor.x,this.cursor.y);var E={charCode:S,width:f.glyphWidth,height:f.glyphHeight,bearingX:-f.glyphLeft-i,bearingY:f.glyphTop+i,advance:f.glyphAdvance,atlasX:this.cursor.x,atlasY:this.cursor.y,atlasWidth:d,atlasHeight:u,atlasIndex:this.cursor.atlasIndex};x.glyphs.set(S,E),this.cursor.x+=d+pe,this.cursor.rowHeight=Math.max(this.cursor.rowHeight,u)}}}catch(R){l.e(R)}finally{l.f()}this.finalizeCurrentTexture(),this.pendingGlyphs=[],this.emit(n.ATLAS_UPDATED_EVENT,{textures:this.textures,glyphCount:this.getGlyphCount()})}}},{key:"finalizeCurrentTexture",value:function(){var a=this.options.maxTextureSize,r=this.cursor.y>0||this.cursor.rowHeight>0,i=Math.min(a,Math.max(this.cursor.x,r?a:1)),s=Math.min(a,this.cursor.y+this.cursor.rowHeight+pe),o=this.ctx.getImageData(0,0,i,s);this.cursor.atlasIndex>=this.textures.length?this.textures.push(o):this.textures[this.cursor.atlasIndex]=o}}])})(bt.EventEmitter);P(Te,"ATLAS_UPDATED_EVENT","atlasUpdated");function zt(e){var n=e.createTexture();return n?(e.bindTexture(e.TEXTURE_2D_ARRAY,n),e.texParameteri(e.TEXTURE_2D_ARRAY,e.TEXTURE_WRAP_S,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D_ARRAY,e.TEXTURE_WRAP_T,e.CLAMP_TO_EDGE),e.texParameteri(e.TEXTURE_2D_ARRAY,e.TEXTURE_MIN_FILTER,e.LINEAR),e.texParameteri(e.TEXTURE_2D_ARRAY,e.TEXTURE_MAG_FILTER,e.LINEAR),e.bindTexture(e.TEXTURE_2D_ARRAY,null),n):null}function Ke(e){var n=1,t=1,a=O(e),r;try{for(a.s();!(r=a.n()).done;){var i=r.value;n=Math.max(n,i.width),t=Math.max(t,i.height)}}catch(s){a.e(s)}finally{a.f()}return[n,t]}function Ft(e,n,t){var a=Ke(t),r=Q(a,2),i=r[0],s=r[1];e.bindTexture(e.TEXTURE_2D_ARRAY,n),e.texImage3D(e.TEXTURE_2D_ARRAY,0,e.RGBA,i,s,t.length,0,e.RGBA,e.UNSIGNED_BYTE,null),t.forEach(function(o,l){e.texSubImage3D(e.TEXTURE_2D_ARRAY,0,0,0,l,o.width,o.height,1,e.RGBA,e.UNSIGNED_BYTE,o.data)}),e.bindTexture(e.TEXTURE_2D_ARRAY,null)}var wn=J.fontSize;function Wn(){var e=`  // -------------------------------------------------------------------------
  // Step 3: Calculate position offset from the shared edge distance
  // -------------------------------------------------------------------------
  vec2 positionOffset = vec2(0.0);

  if (a_positionMode < 4.0) {
    vec2 screenDir = getLabelDirection(a_positionMode);
    float boundaryDistPixels = nodeRadiusPixels * edgeDist;
    positionOffset = screenDir * (boundaryDistPixels + margin);
  }`,n=`#version 300 es

// ============================================================================
// Attributes
// ============================================================================

// Per-character (instanced)
in float a_nodeIndex;        // Index into node data texture
in vec2 a_charOffset;        // Character offset from label origin (pixels)
in vec2 a_charSize;          // Character dimensions (pixels)
in vec4 a_texCoords;         // Atlas coords: (x, y, width, height) in pixels
in float a_atlasLayer;       // Atlas page holding the glyph
in vec4 a_color;             // Text color (RGBA)
in float a_margin;           // Gap between node edge and label (pixels)
in float a_positionMode;     // Position: 0=right, 1=left, 2=above, 3=below, 4=over
in float a_labelWidth;       // Total label width (pixels)
in float a_labelHeight;      // Label height (pixels)
in float a_verticalCenter;   // Vertical center offset from baseline (pixels)
in float a_textHeight;       // Actual text height: maxAscent + maxDescent (pixels)
in float a_labelAngle;       // Label rotation angle (radians)

// Per-vertex (constant quad corners)
in vec2 a_quadCorner;        // Quad corner: [-1,-1], [1,-1], [-1,1], [1,1]

// ============================================================================
// Uniforms
// ============================================================================

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
uniform vec2 u_resolution;
uniform vec2 u_atlasSize;
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_nodeFrameTexture;
uniform int u_nodeFrameTextureWidth;
uniform float u_zoomLabelSizeRatio;
uniform float u_labelPixelSnapping;
uniform float u_pixelRatio;

// ============================================================================
// Varyings
// ============================================================================

out vec3 v_texCoord;
out vec4 v_color;
out float v_fontScale;

// ============================================================================
// Constants
// ============================================================================

const float bias = 255.0 / 254.0;
const float ATLAS_FONT_SIZE = `.concat(H(wn),`;

// ============================================================================
// Helper Functions
// ============================================================================

`).concat(ne,`
`).concat(se,`
`).concat(ce,`
`).concat(Dt,`

// ============================================================================
// Main
// ============================================================================

void main() {
  // -------------------------------------------------------------------------
  // Step 0: Fetch node data + shared edge distance from textures
  // -------------------------------------------------------------------------
  // Node-data texture format: vec4(x, y, size, shapeId)
  // 2D texture layout: texCoord = (index % width, index / width)
  int nodeIdx = int(a_nodeIndex);
  vec4 nodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  vec2 a_anchorPosition = nodeData.xy;
  float a_nodeSize = nodeData.z;

  // Normalized edge distance from the shared frame texture (the frame-pass ran
  // the SDF search once; the label just reads the result).
  float edgeDist = readFrameTexel(u_nodeFrameTexture, u_nodeFrameTextureWidth, nodeIdx).r;

  // Per-node label rotation alignment: 0 = viewport, 1 = label turns with camera.
  float labelRotation = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx).g;

  // Apply zoom-dependent label size scaling
  // Positional values are in CSS pixels; multiply by u_pixelRatio to convert to
  // physical pixels, which is what the NDC conversion (/ u_resolution) expects.
  float zoomScale = u_zoomLabelSizeRatio;
  float margin = a_margin * zoomScale * u_pixelRatio;
  vec2 charOffset = a_charOffset * zoomScale * u_pixelRatio;
  vec2 charSize = a_charSize * zoomScale * u_pixelRatio;
  float labelWidth = a_labelWidth * zoomScale * u_pixelRatio;
  float labelHeight = a_labelHeight * zoomScale;

  // Font scale: ratio of CSS label size to the base atlas font size.
  // Divided by u_pixelRatio because the atlas is generated at ATLAS_FONT_SIZE * pixelRatio,
  // which cancels out the u_pixelRatio in the fragment shader's gamma formula and keeps
  // the anti-aliasing band width consistent across pixel densities.
  v_fontScale = a_labelHeight * zoomScale / (ATLAS_FONT_SIZE * u_pixelRatio);

  // -------------------------------------------------------------------------
  // Step 1: Transform node position to clip space
  // -------------------------------------------------------------------------
  vec3 anchorClip = u_matrix * vec3(a_anchorPosition, 1.0);

  // -------------------------------------------------------------------------
  // Step 2: Convert node size to screen pixels
  // -------------------------------------------------------------------------
  float matrixScaleX = length(vec2(u_matrix[0][0], u_matrix[1][0]));
  float nodeRadiusGraphSpace = a_nodeSize * u_correctionRatio / u_sizeRatio * 2.0;
  float nodeRadiusNDC = nodeRadiusGraphSpace * matrixScaleX;
  float nodeRadiusPixels = nodeRadiusNDC * u_resolution.x / 2.0;

`).concat(e,`

  // -------------------------------------------------------------------------
  // Step 4: Calculate final vertex position
  // -------------------------------------------------------------------------
  vec2 cornerOffset = (a_quadCorner + 1.0) * 0.5;
  vec2 charPixelPos = positionOffset + charOffset + cornerOffset * charSize;

  // Apply text alignment based on position mode
  float verticalCenter = a_verticalCenter * zoomScale * u_pixelRatio;
  float textHeight = a_textHeight * zoomScale * u_pixelRatio;
  float baselineToDescent = textHeight / 2.0 - verticalCenter;
  float baselineToAscent = textHeight / 2.0 + verticalCenter;

  if (a_positionMode < 0.5) {
    // Right: vertically center
    charPixelPos.y += verticalCenter;
  } else if (a_positionMode < 1.5) {
    // Left: right-align and vertically center
    charPixelPos.x -= labelWidth;
    charPixelPos.y += verticalCenter;
  } else if (a_positionMode < 2.5) {
    // Above: center horizontally, bottom of text at anchor
    charPixelPos.x -= labelWidth * 0.5;
    charPixelPos.y -= baselineToDescent;
  } else if (a_positionMode < 3.5) {
    // Below: center horizontally, top of text at anchor
    charPixelPos.x -= labelWidth * 0.5;
    charPixelPos.y += baselineToAscent;
  } else {
    // Over: center both
    charPixelPos.x -= labelWidth * 0.5;
    charPixelPos.y += verticalCenter;
  }

  // Apply label angle rotation. Graph-aligned labels add the camera angle so the
  // whole label orbits the node in lockstep with the frame-pass edge distance.
  float labelAngle = a_labelAngle - labelRotation * u_cameraAngle;
  float la_c = cos(labelAngle);
  float la_s = sin(labelAngle);
  mat2 labelRotMat = mat2(la_c, -la_s, la_s, la_c);
  charPixelPos = labelRotMat * charPixelPos;

  // Snap node center to pixel grid so label/backdrop/attachment move as a unit
  vec2 nodeScreen = vec2(
    (anchorClip.x + 1.0) * u_resolution.x,
    (1.0 - anchorClip.y) * u_resolution.y
  ) * 0.5;
  charPixelPos += (round(nodeScreen) - nodeScreen) * u_labelPixelSnapping;

  // Convert to NDC (flip Y: screen Y-down -> clip Y-up)
  vec2 ndcOffset = vec2(charPixelPos.x, -charPixelPos.y) * 2.0 / u_resolution;
  gl_Position = vec4(anchorClip.xy + ndcOffset, 0.0, 1.0);

  // -------------------------------------------------------------------------
  // Step 5: Texture coordinates
  // -------------------------------------------------------------------------
  v_texCoord = vec3((a_texCoords.xy + cornerOffset * a_texCoords.zw) / u_atlasSize, a_atlasLayer);

  // -------------------------------------------------------------------------
  // Step 6: Pass color
  // -------------------------------------------------------------------------
  v_color = a_color;
  v_color.a *= bias;
}
`);return n}function kn(){var e=`#version 300 es
precision highp float;

in vec3 v_texCoord;
in vec4 v_color;
in float v_fontScale;

uniform mediump sampler2DArray u_atlas;
uniform float u_gamma;
uniform float u_sdfBuffer;
uniform float u_pixelRatio;

// Fragment output (single target - picking handled via separate pass)
out vec4 fragColor;

void main() {
  #ifdef PICKING_MODE
    // Labels are not pickable - discard all fragments in picking mode
    fragColor = vec4(0.0);
    discard;
  #else
    // Sample SDF value from atlas (high = inside glyph, low = outside)
    float sdfValue = texture(u_atlas, v_texCoord).a;

    // Edge threshold: 1.0 - cutoff = 0.75 for default cutoff=0.25
    // This is where the glyph edge is located in the SDF
    float edgeThreshold = 1.0 - u_sdfBuffer;

    // Gamma controls the anti-aliasing band width.
    // Scale inversely with font scale so small labels get a wider AA band
    // (smoother) and large labels get a tighter band (sharper).
    float gamma = u_gamma / (u_pixelRatio * v_fontScale);

    // Pure gamma-based anti-aliasing using smoothstep
    // The AA band extends from (threshold - gamma) to (threshold + gamma)
    float alpha = smoothstep(edgeThreshold - gamma, edgeThreshold + gamma, sdfValue);

    // Premultiplied alpha output for correct blending
    float finalAlpha = v_color.a * alpha;
    fragColor = vec4(v_color.rgb * finalAlpha, finalAlpha);
  #endif
}
`;return e}function Mn(){return["u_matrix","u_sizeRatio","u_correctionRatio","u_cameraAngle","u_resolution","u_atlasSize","u_atlas","u_gamma","u_sdfBuffer","u_pixelRatio","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_nodeFrameTexture","u_nodeFrameTextureWidth","u_zoomLabelSizeRatio","u_labelPixelSnapping"]}function On(){return{vertexShader:Wn(),fragmentShader:kn(),uniforms:Mn()}}function Gn(e,n,t,a){var r,i,s=a.label,o=s===void 0?{}:s,l=(r=o.margin)!==null&&r!==void 0?r:je,_=(i=o.zoomToLabelSizeRatioFunction)!==null&&i!==void 0?i:function(){return 1},b=On(),T=(function(S){function x(m,f,d){var u,c,v,p;if(q(this,x),p=$(this,x,[m,f,d]),P(p,"atlasTexture",null),P(p,"atlasNeedsUpdate",!1),P(p,"labelGlyphCache",new Map),p.atlasFontSize=J.fontSize*it(),p.atlasManager=new Te({fontSize:p.atlasFontSize}),p.gamma=.025,p.sdfBuffer=J.cutoff,p.atlasTexture=zt(m),!p.atlasTexture)throw new Error("NodeLabelProgram: failed to create atlas texture");p.atlasManager.on(Te.ATLAS_UPDATED_EVENT,function(){p.atlasNeedsUpdate=!0});var h={family:((u=o.font)===null||u===void 0?void 0:u.family)||"sans-serif",weight:((c=o.font)===null||c===void 0?void 0:c.weight)||"normal",style:((v=o.font)===null||v===void 0?void 0:v.style)||"normal"};return p.defaultFontKey=p.atlasManager.registerFont(h),p}return K(x,S),X(x,[{key:"getDefinition",value:function(){var f=WebGL2RenderingContext,d=f.FLOAT,u=f.UNSIGNED_BYTE,c=f.TRIANGLE_STRIP;return{VERTICES:4,VERTEX_SHADER_SOURCE:b.vertexShader,FRAGMENT_SHADER_SOURCE:b.fragmentShader,METHOD:c,UNIFORMS:b.uniforms,ATTRIBUTES:[{name:"a_nodeIndex",size:1,type:d},{name:"a_charOffset",size:2,type:d},{name:"a_charSize",size:2,type:d},{name:"a_texCoords",size:4,type:d},{name:"a_atlasLayer",size:1,type:d},{name:"a_color",size:4,type:u,normalized:!0},{name:"a_margin",size:1,type:d},{name:"a_positionMode",size:1,type:d},{name:"a_labelWidth",size:1,type:d},{name:"a_labelHeight",size:1,type:d},{name:"a_verticalCenter",size:1,type:d},{name:"a_textHeight",size:1,type:d},{name:"a_labelAngle",size:1,type:d}],CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:d}],CONSTANT_DATA:[[-1,-1],[1,-1],[-1,1],[1,1]]}}},{key:"prepareLabelGlyphs",value:function(f,d){if(d.hidden||!d.text){this.labelGlyphCache.delete(f);return}var u=d.text,c=d.fontKey||this.defaultFontKey;this.atlasManager.ensureGlyphs(u,c);var v=[],p=[],h=0,g=0,E=0,R=O(u),z;try{for(R.s();!(z=R.n()).done;){var A=z.value,I=A.codePointAt(0);if(I===void 0){v.push(void 0),p.push(h);continue}var y=this.atlasManager.getGlyph(I,c);v.push(y),p.push(h),y&&(h+=y.advance,g=Math.max(g,y.bearingY),E=Math.max(E,y.atlasHeight-y.bearingY))}}catch(N){R.e(N)}finally{R.f()}this.labelGlyphCache.set(f,{glyphs:v,xOffsets:p,totalWidth:h,totalHeight:g+E,verticalCenterOffset:(g-E)/2})}},{key:"processCharacter",value:function(f,d,u,c){var v=this.floats,p=this.STRIDE,h=f*p,g=this.labelGlyphCache.get(d.parentKey);if(!g||!g.glyphs[c]){for(var E=0;E<p;E++)v[h+E]=0;return}var R=g.glyphs[c],z=g.xOffsets[c],A=d.size/this.atlasFontSize,I=ge(d.color),y=h;v[y++]=d.nodeIndex,v[y++]=(z+R.bearingX)*A,v[y++]=-R.bearingY*A,v[y++]=R.atlasWidth*A,v[y++]=R.atlasHeight*A,v[y++]=R.atlasX,v[y++]=R.atlasY,v[y++]=R.atlasWidth,v[y++]=R.atlasHeight,v[y++]=R.atlasIndex,v[y++]=I,v[y++]=d.margin,v[y++]=At[d.position],v[y++]=g.totalWidth*A,v[y++]=d.size,v[y++]=g.verticalCenterOffset*A,v[y++]=g.totalHeight*A,v[y++]=d.labelAngle}},{key:"processLabel",value:function(f,d,u){return this.prepareLabelGlyphs(f,u),V(x,"processLabel",this,3)([f,d,u])}},{key:"updateAtlasTexture",value:function(){if(this.atlasNeedsUpdate){var f=this.atlasManager.getTextures();f.length===0||!this.atlasTexture||(Ft(this.normalProgram.gl,this.atlasTexture,f),this.atlasNeedsUpdate=!1)}}},{key:"setUniforms",value:function(f,d){var u=d.gl,c=d.uniformLocations;u.uniformMatrix3fv(c.u_matrix,!1,f.matrix),u.uniform1f(c.u_sizeRatio,f.sizeRatio),u.uniform1f(c.u_correctionRatio,f.correctionRatio),u.uniform1f(c.u_cameraAngle,f.cameraAngle),u.uniform2f(c.u_resolution,f.width*f.pixelRatio,f.height*f.pixelRatio);var v=Ke(this.atlasManager.getTextures()),p=Q(v,2),h=p[0],g=p[1];u.uniform2f(c.u_atlasSize,h,g),u.activeTexture(u.TEXTURE0),u.bindTexture(u.TEXTURE_2D_ARRAY,this.atlasTexture),u.uniform1i(c.u_atlas,0),c.u_nodeDataTexture!==void 0&&u.uniform1i(c.u_nodeDataTexture,f.nodeDataTextureUnit),c.u_nodeDataTextureWidth!==void 0&&u.uniform1i(c.u_nodeDataTextureWidth,f.nodeDataTextureWidth),c.u_minNodeSize!==void 0&&u.uniform1f(c.u_minNodeSize,f.minNodeSize*f.sizeRatio),u.uniform1i(c.u_nodeFrameTexture,f.nodeFrameTextureUnit),u.uniform1i(c.u_nodeFrameTextureWidth,f.nodeFrameTextureWidth),u.uniform1f(c.u_gamma,this.gamma),u.uniform1f(c.u_sdfBuffer,this.sdfBuffer),u.uniform1f(c.u_pixelRatio,f.pixelRatio),u.uniform1f(c.u_zoomLabelSizeRatio,1/x.zoomToLabelSizeRatioFunction(f.zoomRatio)),u.uniform1f(c.u_labelPixelSnapping,f.labelPixelSnapping)}},{key:"renderProgram",value:function(f,d){this.updateAtlasTexture(),this.atlasManager.hasPendingGlyphs()&&(this.atlasManager.flush(),this.updateAtlasTexture()),V(x,"renderProgram",this,3)([f,d])}},{key:"registerFont",value:function(f){var d=arguments.length>1&&arguments[1]!==void 0?arguments[1]:"normal",u=arguments.length>2&&arguments[2]!==void 0?arguments[2]:"normal";return this.atlasManager.registerFont({family:f,weight:d,style:u})}},{key:"getAtlasManager",value:function(){return this.atlasManager}},{key:"measureLabel",value:function(f,d,u){var c=u||this.defaultFontKey;this.atlasManager.ensureGlyphs(f,c),this.atlasManager.hasPendingGlyphs()&&this.atlasManager.flush();var v=0,p=0,h=0,g=O(f),E;try{for(g.s();!(E=g.n()).done;){var R=E.value,z=R.codePointAt(0);if(z!==void 0){var A=this.atlasManager.getGlyph(z,c);A&&(v+=A.advance,p=Math.max(p,A.bearingY),h=Math.max(h,A.atlasHeight-A.bearingY))}}}catch(y){g.e(y)}finally{g.f()}var I=d/this.atlasFontSize;return{width:v*I,height:d,textHeight:(p+h)*I}}},{key:"ensureGlyphsReady",value:function(f,d){var u=d||this.defaultFontKey,c=O(f),v;try{for(c.s();!(v=c.n()).done;){var p=v.value;this.atlasManager.ensureGlyphs(p,u)}}catch(h){c.e(h)}finally{c.f()}this.atlasManager.flush()}},{key:"kill",value:function(){var f=this.normalProgram.gl;this.atlasTexture&&(f.deleteTexture(this.atlasTexture),this.atlasTexture=null),this.atlasManager.destroy(),this.labelGlyphCache.clear(),V(x,"kill",this,3)([])}}])})(It);return P(T,"labelMargin",l),P(T,"zoomToLabelSizeRatioFunction",_),new T(e,n,t)}var Bn=`#version 300 es
precision highp float;

in float v_edgeDist;

// R32F target: only the .r channel is stored.
out vec4 fragColor;

void main() {
  fragColor = vec4(v_edgeDist, 0.0, 0.0, 0.0);
}
`;function Un(e,n,t){var a=Xe(e),r=ye(e).map(function(m){return"uniform ".concat(m.type," ").concat(m.name,";")}).join(`
`),i=dn(e,t),s=i.code,o=i.multiShape,l=fe(e,n),_=Object.keys(l.specs).map(function(m){return"float v_".concat(m,";")}).join(`
`),b=de(l,{varPrefix:"nodeAttr",baseTexelExpr:"nodeIdx * u_layerAttributeTexelsPerNode",textureWidthUniform:"u_layerAttributeTextureWidth",textureSamplerUniform:"u_layerAttributeTexture"}),T=b.fetchCode,S=b.varyingAssignments,x=`#version 300 es
precision highp float;

uniform float u_cameraAngle;
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform float u_frameTextureWidth;
uniform float u_frameTextureHeight;
uniform sampler2D u_layerAttributeTexture;
uniform int u_layerAttributeTextureWidth;
uniform int u_layerAttributeTexelsPerNode;
`.concat(r,`

in float a_nodeIndex;     // node-data texture index (also the target frame texel)
in float a_positionMode;  // 0=right 1=left 2=above 3=below 4=over
in float a_labelAngle;    // intrinsic label angle (radians)

out float v_edgeDist;

// Shape attributes (plain globals: this pass is vertex-only)
`).concat(_,`

`).concat(ne,`
`).concat(se,`
`).concat(a,`
`).concat(s,`
`).concat(Dt,`

void main() {
  int nodeIdx = int(a_nodeIndex);
`).concat(T,`
`).concat(S,`
  `).concat(o?`// Multi-shape: the shape id lives in the node-data texture's .w channel:
  g_shapeId = int(readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx).w);`:"// Single-shape mode, shape id not needed",`

  // Per-node rotation alignment (0 = viewport, 1 = graph).
  vec4 nodeFlags = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, nodeIdx);
  float nodeRotation = nodeFlags.r;
  float labelRotation = nodeFlags.g;

  // Effective angle: intrinsic (style-given) plus the camera angle when the label
  // is graph-aligned. The companions place the box at this same angle.
  float effectiveAngle = a_labelAngle - labelRotation * u_cameraAngle;

  // The "over" mode (4) sits on the node center, so it has no edge distance.
  float edgeDist = 0.0;
  if (a_positionMode < 4.0) {
    vec2 screenDir = getLabelDirection(a_positionMode);
    // Rotate by the effective label angle. Inlined rather than via rotate2D()
    // because the shape SDFs (getShapeGLSLForShapes) already define that helper
    // for multi-shape programs, and redefining it would be a GLSL error.
    float ea_c = cos(effectiveAngle);
    float ea_s = sin(effectiveAngle);
    vec2 rotatedScreenDir = mat2(ea_c, -ea_s, ea_s, ea_c) * screenDir;
    // Screen (Y-down) -> SDF (Y-up).
    vec2 sdfDir = vec2(rotatedScreenDir.x, -rotatedScreenDir.y);
    // Counter-rotate into the shape's local frame for graph-aligned nodes, so the
    // boundary is queried against the shape's actual on-screen orientation.
    float nodeCa = -u_cameraAngle * nodeRotation;
    float nc = cos(nodeCa), ns = sin(nodeCa);
    sdfDir = mat2(nc, -ns, ns, nc) * sdfDir;
    edgeDist = findEdgeDistance(sdfDir, 1.0);
  }
  v_edgeDist = edgeDist;

  // Scatter to this node's texel center in the frame texture.
  float x = mod(a_nodeIndex, u_frameTextureWidth);
  float y = floor(a_nodeIndex / u_frameTextureWidth);
  vec2 ndc = (vec2(x, y) + 0.5) / vec2(u_frameTextureWidth, u_frameTextureHeight) * 2.0 - 1.0;
  gl_Position = vec4(ndc, 0.0, 1.0);
  gl_PointSize = 1.0;
}
`);return x}var Nt=(function(){function e(n,t){q(this,e),P(this,"uniformLocations",{});var a=t.shapes,r=t.layers,i=t.shapeGlobalIds;if(a.length===0)throw new Error("NodeLabelFramePass: at least one shape must be provided");this.gl=n,this.shapeUniforms=ye(a),this.hasAttributeData=Object.keys(fe(a,r).offsets).length>0,this.vertexShader=Ue(n,Un(a,r,i)),this.fragmentShader=He(n,Bn),this.program=Ve(n,[this.vertexShader,this.fragmentShader]);var s=["u_cameraAngle","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_frameTextureWidth","u_frameTextureHeight","u_layerAttributeTexture","u_layerAttributeTextureWidth","u_layerAttributeTexelsPerNode"].concat(M(this.shapeUniforms.map(function(u){return u.name}))),o=O(s),l;try{for(o.s();!(l=o.n()).done;){var _=l.value;this.uniformLocations[_]=n.getUniformLocation(this.program,_)}}catch(u){o.e(u)}finally{o.f()}var b=e.FLOATS_PER_POINT*4;this.vao=n.createVertexArray(),this.buffer=n.createBuffer(),n.bindVertexArray(this.vao),n.bindBuffer(n.ARRAY_BUFFER,this.buffer);var T=O([["a_nodeIndex",0],["a_positionMode",4],["a_labelAngle",8]]),S;try{for(T.s();!(S=T.n()).done;){var x=Q(S.value,2),m=x[0],f=x[1],d=n.getAttribLocation(this.program,m);d>=0&&(n.enableVertexAttribArray(d),n.vertexAttribPointer(d,1,n.FLOAT,!1,b,f))}}catch(u){T.e(u)}finally{T.f()}n.bindVertexArray(null)}return X(e,[{key:"run",value:function(t,a,r,i,s){if(a!==0){var o=this.gl;o.useProgram(this.program),o.bindVertexArray(this.vao),o.bindBuffer(o.ARRAY_BUFFER,this.buffer),o.bufferData(o.ARRAY_BUFFER,t.subarray(0,a*e.FLOATS_PER_POINT),o.DYNAMIC_DRAW);var l=this.uniformLocations;o.uniform1f(l.u_cameraAngle,i.cameraAngle),o.uniform1i(l.u_nodeDataTexture,i.nodeDataTextureUnit),o.uniform1i(l.u_nodeDataTextureWidth,i.nodeDataTextureWidth),o.uniform1f(l.u_minNodeSize,i.minNodeSize*i.sizeRatio),o.uniform1f(l.u_frameTextureWidth,r.getTextureWidth()),o.uniform1f(l.u_frameTextureHeight,r.getTextureHeight()),this.hasAttributeData&&s&&(s.bind(re),l.u_layerAttributeTexture&&o.uniform1i(l.u_layerAttributeTexture,re),l.u_layerAttributeTextureWidth&&o.uniform1i(l.u_layerAttributeTextureWidth,s.getTextureWidth()),l.u_layerAttributeTexelsPerNode&&o.uniform1i(l.u_layerAttributeTexelsPerNode,s.getTexelsPerItem()));var _=O(this.shapeUniforms),b;try{for(_.s();!(b=_.n()).done;){var T=b.value;$e(o,this.uniformLocations[T.name],T)}}catch(S){_.e(S)}finally{_.f()}r.bindAsRenderTarget(),o.disable(o.BLEND),o.disable(o.DEPTH_TEST),o.drawArrays(o.POINTS,0,a),o.bindFramebuffer(o.FRAMEBUFFER,null),o.bindVertexArray(null)}}},{key:"kill",value:function(){var t=this.gl;t.deleteProgram(this.program),t.deleteShader(this.vertexShader),t.deleteShader(this.fragmentShader),t.deleteBuffer(this.buffer),t.deleteVertexArray(this.vao)}}])})();P(Nt,"FLOATS_PER_POINT",3);function Va(e,n,t,a,r){var i,s=a.label,o=s===void 0?{}:s,l=a.shapes;if(l.length===0)throw new Error("createNodeProgram: at least one shape must be provided in 'shapes'");var _={},b=[],T;l.forEach(function(E,R){var z=Qt(E);R===0&&(T=z),_[E.name]=R,b[R]=Jt(z)});var S=M(a.layers),x=ht({shapes:l,layers:S,shapeGlobalIds:l.length>1?b:void 0,antialias:r}),m=Gn(e,null,t,{label:o}),f=Pn(e,null,t,{shapes:l,layers:S,getAttributeTexture:function(){return g.getAttributeTexture()},label:o,shapeGlobalIds:l.length>1?b:void 0}),d=zn(e,n,t,{label:o}),u=a.labelAttachments&&Object.keys(a.labelAttachments).length>0?bn(e,null,t,{label:o}):null,c=new Nt(e,{shapes:l,layers:S,shapeGlobalIds:l.length>1?b:void 0}),v=Ne(l,S),p=Z(v),h=(i=(function(E){function R(z,A,I){var y;q(this,R),y=$(this,R,[z,A,I]),P(y,"layerLifecycles",new Map),P(y,"layersNeedingRegeneration",new Set),P(y,"attrDescriptors",[]),y._pickingBuffer=A;var N=h.layerTextures.get(z);N||(N=new Ie(z,p),h.layerTextures.set(z,N)),y.layerAttributeTexture=N;var D=h.textureRefCounts.get(z)||0;h.textureRefCounts.set(z,D+1),y.packedAttributeData=new Float32Array(p.floatsPerItem),S.forEach(function(W,F){if(W.lifecycle){var w={gl:z,renderer:{refresh:function(){return I.refresh()}},getUniformLocation:function(B){return z.getUniformLocation(y.normalProgram.program,B)},requestShaderRegeneration:function(){y.layersNeedingRegeneration.add(F)},requestRefresh:function(){I.refresh()}},L=W.lifecycle(w);y.layerLifecycles.set(F,L)}}),y.layerLifecycles.forEach(function(W){var F;(F=W.init)===null||F===void 0||F.call(W)});var C=new Map;return y.layerLifecycles.forEach(function(W,F){W.getAttributeData&&C.set(F,W)}),y.attrDescriptors=ze(v,p,C),y}return K(R,E),X(R,[{key:"getDefinition",value:function(){var A=WebGL2RenderingContext,I=A.FLOAT,y=A.TRIANGLE_STRIP;return{VERTICES:4,VERTEX_SHADER_SOURCE:x.vertexShader,FRAGMENT_SHADER_SOURCE:x.fragmentShader,METHOD:y,UNIFORMS:x.uniforms,ATTRIBUTES:x.attributes,CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:I}],CONSTANT_DATA:[[-1,-1],[1,-1],[-1,1],[1,1]]}}},{key:"maybeRegenerateShaders",value:function(){var A=this;if(this.layersNeedingRegeneration.size!==0){S=S.map(function(F,w){if(A.layersNeedingRegeneration.has(w)){var L=A.layerLifecycles.get(w);if(L!=null&&L.regenerate){var k=L.regenerate();return ae(ae({},k),{},{lifecycle:F.lifecycle})}}return F}),this.layersNeedingRegeneration.clear(),x=ht({shapes:l,layers:S,shapeGlobalIds:l.length>1?b:void 0,antialias:this.renderer.getSetting("antialiasNodes")});var I=this.normalProgram.gl,y=this.normalProgram,N=y.program,D=y.buffer,C=y.vertexShader,W=y.fragmentShader;I.deleteProgram(N),I.deleteBuffer(D),I.deleteShader(C),I.deleteShader(W),this.normalProgram=this.getProgramInfo("normal",I,x.vertexShader,x.fragmentShader,this._pickingBuffer)}}},{key:"getAttributeTexture",value:function(){return this.layerAttributeTexture}},{key:"uploadLayerTexture",value:function(){this.layerAttributeTexture.upload()}},{key:"process",value:function(A,I,y,N){var D=I*this.STRIDE;if(y.visibility==="hidden"){for(var C=D+this.STRIDE;D<C;D++)this.floats[D]=0;this.floats[I*this.STRIDE]=Pt;return}this.processVisibleItem(Me(A),D,y,N)}},{key:"processVisibleItem",value:function(A,I,y,N){var D,C=this.floats,W=this.ints;if(C[I++]=N,W[I++]=A,C[I++]=(D=y.opacity)!==null&&D!==void 0?D:1,p.floatsPerItem!==0){var F=this.packedAttributeData;Fe(this.attrDescriptors,y,F,y.color,this.layerLifecycles,0),this.layerAttributeTexture.updateAllAttributesAtRow(N,F)}}},{key:"setUniforms",value:function(A,I){var y=this,N=I.gl,D=I.uniformLocations;D.u_matrix&&N.uniformMatrix3fv(D.u_matrix,!1,A.matrix),D.u_sizeRatio&&N.uniform1f(D.u_sizeRatio,A.sizeRatio),D.u_correctionRatio&&N.uniform1f(D.u_correctionRatio,A.correctionRatio),D.u_pickingPadding&&N.uniform1f(D.u_pickingPadding,A.nodePickingPadding),D.u_cameraAngle&&N.uniform1f(D.u_cameraAngle,A.cameraAngle),D.u_nodeDataTexture&&N.uniform1i(D.u_nodeDataTexture,A.nodeDataTextureUnit),D.u_nodeDataTextureWidth&&N.uniform1i(D.u_nodeDataTextureWidth,A.nodeDataTextureWidth),D.u_minNodeSize&&N.uniform1f(D.u_minNodeSize,A.minNodeSize*A.sizeRatio),D.u_layerAttributeTexture&&(this.layerAttributeTexture.bind(re),N.uniform1i(D.u_layerAttributeTexture,re)),D.u_layerAttributeTextureWidth&&N.uniform1i(D.u_layerAttributeTextureWidth,this.layerAttributeTexture.getTextureWidth()),D.u_layerAttributeTexelsPerNode&&N.uniform1i(D.u_layerAttributeTexelsPerNode,this.layerAttributeTexture.getTexelsPerItem()),l.forEach(function(C){C.uniforms.forEach(function(W){y.setTypedUniform(W,I)})}),S.forEach(function(C){C.uniforms.forEach(function(W){y.setTypedUniform(W,I)})})}},{key:"render",value:function(A,I,y){this.maybeRegenerateShaders(),V(R,"render",this,3)([A,I,y])}},{key:"renderProgram",value:function(A,I){var y=I.gl,N=I.program;y.useProgram(N),I===this.normalProgram&&this.layerLifecycles.forEach(function(D){var C;(C=D.beforeRender)===null||C===void 0||C.call(D)}),V(R,"renderProgram",this,3)([A,I])}},{key:"kill",value:function(){this.layerLifecycles.forEach(function(y){var N;(N=y.kill)===null||N===void 0||N.call(y)}),this.layerLifecycles.clear();var A=this.normalProgram.gl,I=(h.textureRefCounts.get(A)||1)-1;I<=0?(this.layerAttributeTexture.kill(),h.layerTextures.delete(A),h.textureRefCounts.delete(A)):h.textureRefCounts.set(A,I),V(R,"kill",this,3)([])}}])})(ue),P(i,"layerTextures",new WeakMap),P(i,"textureRefCounts",new WeakMap),i),g=new h(e,null,t);return{nodeProgram:g,labelProgram:m,backdropProgram:f,labelBackgroundProgram:d,attachmentProgram:u,framePass:c,shapeSlug:T,shapeNameToIndex:l.length>1?_:void 0,shapeGlobalIds:l.length>1?b:void 0}}function wt(e,n,t){return e.apply(n,t)}var ie=6;function Se(e){var n=e.offsets,t=e.specs,a=e.floatsPerItem,r=Object.keys(n);if(r.length===0||a===0)return{uniformDeclarations:"",uniformNames:[],vertexVaryingDeclarations:"",fragmentVaryingDeclarations:"",fetchCode:"",varyingAssignments:""};var i=`
uniform sampler2D u_edgeAttributeTexture;
uniform int u_edgeAttributeTextureWidth;
uniform int u_edgeAttributeTexelsPerEdge;`,s=["u_edgeAttributeTexture","u_edgeAttributeTextureWidth","u_edgeAttributeTexelsPerEdge"],o=r.map(function(x){var m=t[x].size===1?"float":"vec".concat(t[x].size);return"".concat(m," v_").concat(x,";")}),l=o.map(function(x){return"out ".concat(x)}).join(`
`),_=o.map(function(x){return"in ".concat(x)}).join(`
`),b=de(e,{varPrefix:"attr",baseTexelExpr:"edgeIdx * u_edgeAttributeTexelsPerEdge",textureWidthUniform:"u_edgeAttributeTextureWidth",textureSamplerUniform:"u_edgeAttributeTexture"}),T=b.fetchCode,S=b.varyingAssignments;return{uniformDeclarations:i,uniformNames:s,vertexVaryingDeclarations:l,fragmentVaryingDeclarations:_,fetchCode:T,varyingAssignments:S}}function Hn(e){return`
float findSourceClampT_`.concat(e,`(vec2 source, float sourceSize, int sourceShapeId, float sourceRotateAlign, vec2 target, float margin) {
  float lo = 0.0, hi = 0.5;
  float nodeExtent = sourceSize * u_correctionRatio / u_sizeRatio * 2.0;
  float effectiveSize = 1.0 - u_correctionRatio / nodeExtent;

  // Counter-rotate the query point so viewport-aligned nodes (rotateAlign=0) are
  // clamped against their on-screen orientation; graph-aligned nodes skip it.
  float ca = u_cameraAngle * (1.0 - sourceRotateAlign);
  float rc = cos(ca), rs = sin(ca);
  mat2 rot = mat2(rc, -rs, rs, rc);

  for (int i = 0; i < 12; i++) {
    float mid = (lo + hi) * 0.5;
    vec2 pos = path_`).concat(e,`_position(mid, source, target);
    vec2 localPos = rot * ((pos - source) / nodeExtent);
    float sdf = querySDF(sourceShapeId, localPos, effectiveSize);
    if (sdf < 0.0) lo = mid;
    else hi = mid;
  }

  float pathLen = path_`).concat(e,`_length(source, target);
  float marginT = (margin * u_correctionRatio / u_sizeRatio) / pathLen;
  return (lo + hi) * 0.5 + marginT;
}
`)}function Vn(e){return`
float findTargetClampT_`.concat(e,`(vec2 source, vec2 target, float targetSize, int targetShapeId, float targetRotateAlign, float margin) {
  float lo = 0.5, hi = 1.0;
  float nodeExtent = targetSize * u_correctionRatio / u_sizeRatio * 2.0;
  float effectiveSize = 1.0 - u_correctionRatio / nodeExtent;

  // See findSourceClampT_ for the rotation rationale.
  float ca = u_cameraAngle * (1.0 - targetRotateAlign);
  float rc = cos(ca), rs = sin(ca);
  mat2 rot = mat2(rc, -rs, rs, rc);

  for (int i = 0; i < 12; i++) {
    float mid = (lo + hi) * 0.5;
    vec2 pos = path_`).concat(e,`_position(mid, source, target);
    vec2 localPos = rot * ((pos - target) / nodeExtent);
    float sdf = querySDF(targetShapeId, localPos, effectiveSize);
    if (sdf < 0.0) hi = mid;
    else lo = mid;
  }

  float pathLen = path_`).concat(e,`_length(source, target);
  float marginT = (margin * u_correctionRatio / u_sizeRatio) / pathLen;
  return (lo + hi) * 0.5 - marginT;
}
`)}function Wt(e){return`
// Auto-generated numerical tangent (from position via finite differences)
vec2 path_`.concat(e,`_tangent(float t, vec2 source, vec2 target) {
  float epsilon = 0.001;
  float t1 = max(0.0, t - epsilon);
  float t2 = min(1.0, t + epsilon);
  vec2 p1 = path_`).concat(e,`_position(t1, source, target);
  vec2 p2 = path_`).concat(e,`_position(t2, source, target);
  return normalize(p2 - p1);
}

// Auto-generated normal (perpendicular to tangent)
vec2 path_`).concat(e,`_normal(float t, vec2 source, vec2 target) {
  vec2 tangent = path_`).concat(e,`_tangent(t, source, target);
  return vec2(-tangent.y, tangent.x);
}
`)}function qa(e){return`
// Rotate a 2D vector by angle (counter-clockwise)
vec2 `.concat(e,`_rotate(vec2 v, float angle) {
  float c = cos(angle);
  float s = sin(angle);
  return vec2(c * v.x - s * v.y, s * v.x + c * v.y);
}
`)}function qn(e){return`
// Auto-generated path length (samples position 16 times)
float path_`.concat(e,`_length(vec2 source, vec2 target) {
  float len = 0.0;
  vec2 prev = path_`).concat(e,`_position(0.0, source, target);
  for (int i = 1; i <= 16; i++) {
    float t = float(i) / 16.0;
    vec2 curr = path_`).concat(e,`_position(t, source, target);
    len += length(curr - prev);
    prev = curr;
  }
  return len;
}
`)}function Xn(e){return`
// Auto-generated closest_t (coarse sample + ternary search)
float path_`.concat(e,`_closest_t(vec2 p, vec2 source, vec2 target) {
  // Coarse search: find best among 10 samples
  float bestT = 0.0;
  float bestDist = 1e10;
  for (int i = 0; i <= 10; i++) {
    float t = float(i) / 10.0;
    vec2 pos = path_`).concat(e,`_position(t, source, target);
    float d = length(p - pos);
    if (d < bestDist) {
      bestDist = d;
      bestT = t;
    }
  }

  // Refine with ternary search
  float lo = max(0.0, bestT - 0.1);
  float hi = min(1.0, bestT + 0.1);
  for (int i = 0; i < 10; i++) {
    float mid1 = lo + (hi - lo) / 3.0;
    float mid2 = hi - (hi - lo) / 3.0;
    float d1 = length(p - path_`).concat(e,`_position(mid1, source, target));
    float d2 = length(p - path_`).concat(e,`_position(mid2, source, target));
    if (d1 < d2) {
      hi = mid2;
    } else {
      lo = mid1;
    }
  }
  return (lo + hi) * 0.5;
}
`)}function jn(e){return`
// Auto-generated signed distance (via closest_t + normal)
float path_`.concat(e,`_distance(vec2 p, vec2 source, vec2 target) {
  float closestT = path_`).concat(e,`_closest_t(p, source, target);
  vec2 closest = path_`).concat(e,`_position(closestT, source, target);
  vec2 diff = p - closest;
  float dist = length(diff);
  if (dist < 0.0001) return 0.0;

  // Get normal at closest point
  vec2 normal = path_`).concat(e,`_normal(closestT, source, target);
  return dist * sign(dot(diff, normal));
}
`)}function Yn(e){return`
// Auto-generated t_at_distance (binary search)
float path_`.concat(e,`_t_at_distance(float targetDist, vec2 source, vec2 target) {
  if (targetDist <= 0.0) return 0.0;

  float totalLen = path_`).concat(e,`_length(source, target);
  if (targetDist >= totalLen) return 1.0;

  // Binary search for t
  float lo = 0.0, hi = 1.0;
  for (int i = 0; i < 12; i++) {
    float mid = (lo + hi) * 0.5;

    // Compute arc length from 0 to mid
    float arcLen = 0.0;
    vec2 prev = path_`).concat(e,`_position(0.0, source, target);
    for (int j = 1; j <= 8; j++) {
      float t = mid * float(j) / 8.0;
      vec2 curr = path_`).concat(e,`_position(t, source, target);
      arcLen += length(curr - prev);
      prev = curr;
    }

    if (arcLen < targetDist) {
      lo = mid;
    } else {
      hi = mid;
    }
  }
  return (lo + hi) * 0.5;
}
`)}function De(e,n){var t=new RegExp("\\b(float|vec[234]|void|int|bool)\\s+".concat(n,"\\s*\\("));return t.test(e)}function kt(e,n){var t=[];return De(n,"path_".concat(e,"_length"))||t.push(qn(e)),De(n,"path_".concat(e,"_closest_t"))||t.push(Xn(e)),De(n,"path_".concat(e,"_distance"))||t.push(jn(e)),De(n,"path_".concat(e,"_t_at_distance"))||t.push(Yn(e)),t.length>0?`
// ============================================================================
// Auto-generated fallback functions (path only provided position)
// ============================================================================
`.concat(t.join(`
`)):""}function Mt(e){var n,t,a,r=e.paths,i=e.layers,s=(n=e.extremities)!==null&&n!==void 0?n:[];if(r.length===0)throw new Error("At least one path is required in 'paths'");if(i.length===0)throw new Error("At least one layer is required in 'layers'");var o=(t=e.defaultHead)!==null&&t!==void 0?t:"none",l=(a=e.defaultTail)!==null&&a!==void 0?a:"none";return{paths:r,extremities:s,layers:i,path:r[0],layer:i[0],defaultHead:o,defaultTail:l}}var Ot=WebGL2RenderingContext,be=Ot.FLOAT,mt=Ot.UNSIGNED_BYTE;function $n(e,n,t){var a=new Set(["u_matrix","u_sizeRatio","u_correctionRatio","u_zoomRatio","u_pixelRatio","u_cameraAngle","u_minEdgeThickness","u_pickingPadding","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_edgeDataTexture","u_edgeDataTextureWidth","u_edgeFrameTexture","u_edgeFrameTextureWidth","u_edgeAttributeTexture","u_edgeAttributeTextureWidth","u_edgeAttributeTexelsPerEdge"]),r=new Set(a);return e.forEach(function(i){return i.uniforms.forEach(function(s){return r.add(s.name)})}),n.forEach(function(i){return i.uniforms.forEach(function(s){return r.add(s.name)})}),t.forEach(function(i){return i.uniforms.forEach(function(s){return r.add(s.name)})}),Array.from(r)}function Ze(e){var n=new Set,t=[],a=O(e),r;try{for(a.s();!(r=a.n()).done;){var i=r.value;n.has(i.name)||(n.add(i.name),t.push("// Path: ".concat(i.name)),t.push(i.glsl),t.push(Wt(i.name)),t.push(kt(i.name,i.glsl)))}}catch(s){a.e(s)}finally{a.f()}return t.join(`

`)}function Kn(e){var n=[],t=O(e),a;try{for(t.s();!(a=t.n()).done;){var r=a.value;n.push("// Extremity: ".concat(r.name)),n.push(r.glsl)}}catch(i){t.e(i)}finally{t.f()}return n.join(`

`)}var Zn=[{queryName:"queryPathPosition",pathFunc:"position",returnType:"vec2",params:"float t, vec2 source, vec2 target",args:"t, source, target"},{queryName:"queryPathTangent",pathFunc:"tangent",returnType:"vec2",params:"float t, vec2 source, vec2 target",args:"t, source, target"},{queryName:"queryPathNormal",pathFunc:"normal",returnType:"vec2",params:"float t, vec2 source, vec2 target",args:"t, source, target"},{queryName:"queryPathLength",pathFunc:"length",returnType:"float",params:"vec2 source, vec2 target",args:"source, target"},{queryName:"queryPathClosestT",pathFunc:"closest_t",returnType:"float",params:"vec2 p, vec2 source, vec2 target",args:"p, source, target"}];function Qn(e,n){var t=n.queryName,a=n.pathFunc,r=n.returnType,i=n.params,s=n.args;if(e.length===1)return"".concat(r," ").concat(t,"(int pathId, ").concat(i,`) {
  return path_`).concat(e[0].name,"_").concat(a,"(").concat(s,`);
}`);var o=e.map(function(l,_){return"    case ".concat(_,": return path_").concat(l.name,"_").concat(a,"(").concat(s,");")}).join(`
`);return"".concat(r," ").concat(t,"(int pathId, ").concat(i,`) {
  switch (pathId) {
`).concat(o,`
    default: return path_`).concat(e[0].name,"_").concat(a,"(").concat(s,`);
  }
}`)}function Qe(e){return Zn.map(function(n){return Qn(e,n)}).join(`

`)}function Jn(e){if(e.length===1)return`float queryExtremitySDF(int extremityId, vec2 uv, float lengthRatio, float widthRatio) {
  return extremity_`.concat(e[0].name,`(uv, lengthRatio, widthRatio);
}`);var n=e.map(function(t,a){return"    case ".concat(a,": return extremity_").concat(t.name,"(uv, lengthRatio, widthRatio);")}).join(`
`);return`float queryExtremitySDF(int extremityId, vec2 uv, float lengthRatio, float widthRatio) {
  switch (extremityId) {
`.concat(n,`
    default: return extremity_`).concat(e[0].name,`(uv, lengthRatio, widthRatio);
  }
}`)}function ea(e){var n=[],t=O(e),a;try{for(t.s();!(a=t.n()).done;){var r=a.value;n.push(Hn(r.name)),n.push(Vn(r.name))}}catch(o){t.e(o)}finally{t.f()}if(e.length===1)n.push(`
float queryFindSourceClampT(int pathId, vec2 source, float sourceSize, int sourceShapeId, float sourceRotateAlign, vec2 target, float margin) {
  return findSourceClampT_`.concat(e[0].name,`(source, sourceSize, sourceShapeId, sourceRotateAlign, target, margin);
}

float queryFindTargetClampT(int pathId, vec2 source, vec2 target, float targetSize, int targetShapeId, float targetRotateAlign, float margin) {
  return findTargetClampT_`).concat(e[0].name,`(source, target, targetSize, targetShapeId, targetRotateAlign, margin);
}`));else{var i=e.map(function(o,l){return"    case ".concat(l,": return findSourceClampT_").concat(o.name,"(source, sourceSize, sourceShapeId, sourceRotateAlign, target, margin);")}).join(`
`),s=e.map(function(o,l){return"    case ".concat(l,": return findTargetClampT_").concat(o.name,"(source, target, targetSize, targetShapeId, targetRotateAlign, margin);")}).join(`
`);n.push(`
float queryFindSourceClampT(int pathId, vec2 source, float sourceSize, int sourceShapeId, float sourceRotateAlign, vec2 target, float margin) {
  switch (pathId) {
`.concat(i,`
    default: return findSourceClampT_`).concat(e[0].name,`(source, sourceSize, sourceShapeId, sourceRotateAlign, target, margin);
  }
}

float queryFindTargetClampT(int pathId, vec2 source, vec2 target, float targetSize, int targetShapeId, float targetRotateAlign, float margin) {
  switch (pathId) {
`).concat(s,`
    default: return findTargetClampT_`).concat(e[0].name,`(source, target, targetSize, targetShapeId, targetRotateAlign, margin);
  }
}`))}return n.join(`

`)}function ta(e,n,t,a,r){var i=Z([].concat(M(e),M(t))),s=Se(i),o=fe(a,r),l=Object.keys(o.offsets),_=function(E){var R=o.specs[E].size;return R===1?"float":"vec".concat(R)},b=l.map(function(g){return"".concat(_(g)," v_source_").concat(g,`;
`).concat(_(g)," v_target_").concat(g,";")}).join(`
`),T=de(o,{varPrefix:"srcNodeAttr",baseTexelExpr:"srcIdx * u_layerAttributeTexelsPerNode",textureWidthUniform:"u_layerAttributeTextureWidth",textureSamplerUniform:"u_layerAttributeTexture",outputPrefix:"v_source_"}),S=de(o,{varPrefix:"tgtNodeAttr",baseTexelExpr:"tgtIdx * u_layerAttributeTexelsPerNode",textureWidthUniform:"u_layerAttributeTextureWidth",textureSamplerUniform:"u_layerAttributeTexture",outputPrefix:"v_target_"}),x=l.map(function(g){return"".concat(_(g)," g_").concat(g,";")}).join(`
`),m=l.map(function(g){return"  g_".concat(g," = v_source_").concat(g,";")}).join(`
`),f=l.map(function(g){return"  g_".concat(g," = v_target_").concat(g,";")}).join(`
`),d=new Set,u=[],c=function(E){d.has(E.name)||(d.add(E.name),u.push("uniform ".concat(E.type," ").concat(E.name,";")))};e.forEach(function(g){return g.uniforms.forEach(c)}),n.forEach(function(g){return g.uniforms.forEach(c)});var v=n.map(function(g){return H(g.widthFactor)}).join(", "),p=wt(Math.max,Math,M(e.map(function(g){return g.minBodyLengthRatio||0}))),h=`#version 300 es

// Node and edge data textures
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_edgeDataTexture;
uniform int u_edgeDataTextureWidth;

// Edge attribute texture (for path-specific attributes like curvature)
`.concat(s.uniformDeclarations,`

// Node attribute texture (for node shape attributes)
uniform sampler2D u_layerAttributeTexture;
uniform int u_layerAttributeTextureWidth;
uniform int u_layerAttributeTexelsPerNode;

// Render params needed for clamping
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
uniform float u_minEdgeThickness;

// Edge-frame texture dimensions, for scattering each point to its texel
uniform float u_frameTextureWidth;
uniform float u_frameTextureHeight;

// Custom path/extremity uniforms
`).concat(u.join(`
`),`

// Path attribute varyings \u2014 assigned so path functions can read them as globals
`).concat(s.vertexVaryingDeclarations,`

// Node size varyings \u2014 read by path functions like loop
out float v_sourceNodeSize;
out float v_targetNodeSize;

// Node shape attributes per endpoint, and the ones querySDF reads
`).concat(b,`
`).concat(x,`

// Scattered output written to the edge-frame texel: [tStart, tEnd, straightenFactor, pathLength]
out vec4 v_clamp;

// Extremity width factor array (needed for extremityScale computation)
const float EXTREMITY_WIDTH_FACTORS[`).concat(n.length,"] = float[](").concat(v,`);

// Node-data fetch helpers (geometry texel + rotation-flags texel)
`).concat(ne,`
`).concat(se,`

// Shape SDFs for node boundary clamping
`).concat(en(),`
`).concat(tn(new Set(l)),`

// Path functions
`).concat(Ze(e),`
`).concat(Qe(e),`
`).concat(ea(e),`

void main() {
  // One point per edge-data row; the row index is the edge-frame texel target.
  int edgeIdx = gl_VertexID;
  int texel0Idx = edgeIdx * 2;
  int texel1Idx = edgeIdx * 2 + 1;
  ivec2 edgeTexCoord0 = ivec2(texel0Idx % u_edgeDataTextureWidth, texel0Idx / u_edgeDataTextureWidth);
  ivec2 edgeTexCoord1 = ivec2(texel1Idx % u_edgeDataTextureWidth, texel1Idx / u_edgeDataTextureWidth);
  vec4 edgeData0 = texelFetch(u_edgeDataTexture, edgeTexCoord0, 0);
  vec4 edgeData1 = texelFetch(u_edgeDataTexture, edgeTexCoord1, 0);

  int srcIdx = int(edgeData0.x);
  int tgtIdx = int(edgeData0.y);
  float a_thickness = edgeData0.z;
  float a_headLengthRatio = edgeData1.x;
  float a_tailLengthRatio = edgeData1.y;
  int pathId = int(edgeData1.z);
  int extremityPacked = int(edgeData1.w);
  int headId = extremityPacked >> 4;
  int tailId = extremityPacked & 15;

  // Fetch path/layer attributes and assign to path-function globals
`).concat(s.fetchCode,`
`).concat(s.varyingAssignments,`

  // Fetch node shape attributes for both endpoints
`).concat(T.fetchCode,`
`).concat(T.varyingAssignments,`
`).concat(S.fetchCode,`
`).concat(S.varyingAssignments,`

  // Fetch node geometry (texel 0) and rotation flags (texel 1).
  vec4 srcNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx);
  vec4 tgtNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx);

  vec2 a_source = srcNodeData.xy;
  vec2 a_target = tgtNodeData.xy;
  float a_sourceSize = srcNodeData.z;
  float a_targetSize = tgtNodeData.z;
  float a_sourceShapeId = srcNodeData.w;
  float a_targetShapeId = tgtNodeData.w;
  // Per-node rotation alignment (0 = viewport, 1 = graph), for boundary clamping.
  float a_sourceRotateAlign = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx).r;
  float a_targetRotateAlign = readNodeFlags(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx).r;

  v_sourceNodeSize = a_sourceSize;
  v_targetNodeSize = a_targetSize;

  float headLengthRatio = a_headLengthRatio;
  float tailLengthRatio = a_tailLengthRatio;
  float headWidthFactor = EXTREMITY_WIDTH_FACTORS[headId];
  float tailWidthFactor = EXTREMITY_WIDTH_FACTORS[tailId];
  float minBodyLengthRatio = `).concat(H(p),`;

  // Thickness in WebGL units (needed to compute clamping margin and extremity lengths)
  float pixelsThickness = max(a_thickness, u_minEdgeThickness * u_sizeRatio);
  float webGLThickness = pixelsThickness * u_correctionRatio / u_sizeRatio;

  // SDF clamping: find where the edge body meets the node boundaries. Always
  // searched (ungated) so labels get a true boundary clamp; the body re-applies
  // its extremity gating in-shader.
`).concat(m,`
  float tStart = queryFindSourceClampT(pathId, a_source, a_sourceSize, int(a_sourceShapeId), a_sourceRotateAlign, a_target, 0.0);
`).concat(f,`
  float tEnd = queryFindTargetClampT(pathId, a_source, a_target, a_targetSize, int(a_targetShapeId), a_targetRotateAlign, 0.0);

  // straightenFactor (frame .z) is consumed only by the body, which runs to the
  // node center when an extremity is absent. Derive the straightening math from
  // these gated clamps \u2014 not the ungated boundary ones above \u2014 so it matches the
  // geometry it drives. The ungated tStart/tEnd remain what labels read.
  float bodyTStart = tailLengthRatio > 0.0 ? tStart : 0.0;
  float bodyTEnd = headLengthRatio > 0.0 ? tEnd : 1.0;

  // Path length and zone boundaries (needed for straightening check)
  float pathLength = queryPathLength(pathId, a_source, a_target);
  float visibleLength = pathLength * (bodyTEnd - bodyTStart);

  float headLength = headLengthRatio * webGLThickness;
  float tailLength = tailLengthRatio * webGLThickness;
  float minBodyLength = minBodyLengthRatio * webGLThickness;

  float totalNeededLength = headLength + tailLength + minBodyLength;
  float extremityScale = 1.0;
  if (totalNeededLength > visibleLength && totalNeededLength > 0.0001) {
    extremityScale = visibleLength / totalNeededLength;
    headLength *= extremityScale;
    tailLength *= extremityScale;
  }

  float headLengthT = pathLength > 0.0001 ? headLength / pathLength : 0.0;
  float tailLengthT = pathLength > 0.0001 ? tailLength / pathLength : 0.0;

  float tTailEnd = bodyTStart + tailLengthT;
  float tHeadStart = bodyTEnd - headLengthT;
  if (tTailEnd > tHeadStart) {
    float mid = (bodyTStart + bodyTEnd) * 0.5;
    tTailEnd = mid;
    tHeadStart = mid;
  }

  // Straighten factor: blend toward straight line when path twists in extremity zones
  float straightenFactor = 0.0;
  {
    float maxDeviation = 0.0;
    if (tailLengthT > 0.0001) {
      vec2 tailTang = queryPathTangent(pathId, tTailEnd, a_source, a_target);
      vec2 tailChord = queryPathPosition(pathId, bodyTStart, a_source, a_target)
                     - queryPathPosition(pathId, tTailEnd, a_source, a_target);
      float tailChordLen = length(tailChord);
      if (tailChordLen > 0.0001) {
        maxDeviation = max(maxDeviation, 1.0 - dot(-tailTang, tailChord / tailChordLen));
      }
    }
    if (headLengthT > 0.0001) {
      vec2 headTang = queryPathTangent(pathId, tHeadStart, a_source, a_target);
      vec2 headChord = queryPathPosition(pathId, bodyTEnd, a_source, a_target)
                     - queryPathPosition(pathId, tHeadStart, a_source, a_target);
      float headChordLen = length(headChord);
      if (headChordLen > 0.0001) {
        maxDeviation = max(maxDeviation, 1.0 - dot(headTang, headChord / headChordLen));
      }
    }
    straightenFactor = smoothstep(0.035, 0.5, maxDeviation);
  }

  // When straightening, blend the ungated tStart/tEnd (the label-facing clamps)
  // toward straight-line clamp positions.
  if (straightenFactor > 0.001) {
    if (tailLengthRatio > 0.0) {
`).concat(m,`
      float srcExtent = a_sourceSize * u_correctionRatio / u_sizeRatio * 2.0;
      float srcEffective = 1.0 - u_correctionRatio / srcExtent;
      float srcCa = u_cameraAngle * (1.0 - a_sourceRotateAlign);
      mat2 srcRot = mat2(cos(srcCa), -sin(srcCa), sin(srcCa), cos(srcCa));
      float lo = 0.0, hi = 0.5;
      for (int i = 0; i < 12; i++) {
        float mid = (lo + hi) * 0.5;
        vec2 pos = mix(a_source, a_target, mid);
        vec2 localPos = srcRot * ((pos - a_source) / srcExtent);
        float sdf = querySDF(int(a_sourceShapeId), localPos, srcEffective);
        if (sdf < 0.0) lo = mid; else hi = mid;
      }
      tStart = mix(tStart, (lo + hi) * 0.5, straightenFactor);
    }
    if (headLengthRatio > 0.0) {
`).concat(f,`
      float tgtExtent = a_targetSize * u_correctionRatio / u_sizeRatio * 2.0;
      float tgtEffective = 1.0 - u_correctionRatio / tgtExtent;
      float tgtCa = u_cameraAngle * (1.0 - a_targetRotateAlign);
      mat2 tgtRot = mat2(cos(tgtCa), -sin(tgtCa), sin(tgtCa), cos(tgtCa));
      float lo = 0.5, hi = 1.0;
      for (int i = 0; i < 12; i++) {
        float mid = (lo + hi) * 0.5;
        vec2 pos = mix(a_source, a_target, mid);
        vec2 localPos = tgtRot * ((pos - a_target) / tgtExtent);
        float sdf = querySDF(int(a_targetShapeId), localPos, tgtEffective);
        if (sdf < 0.0) hi = mid; else lo = mid;
      }
      tEnd = mix(tEnd, (lo + hi) * 0.5, straightenFactor);
    }
  }

  v_clamp = vec4(tStart, tEnd, straightenFactor, pathLength);

  // Scatter this point to its edge's texel center in the frame texture.
  float x = mod(float(edgeIdx), u_frameTextureWidth);
  float y = floor(float(edgeIdx) / u_frameTextureWidth);
  vec2 ndc = (vec2(x, y) + 0.5) / vec2(u_frameTextureWidth, u_frameTextureHeight) * 2.0 - 1.0;
  gl_Position = vec4(ndc, 0.0, 1.0);
  gl_PointSize = 1.0;
}
`);return h}var Ce=0,pt=1,Pe=2;function na(e,n,t){var a=[];t&&(a.push([Ce,0,-1],[Ce,0,1]),a.push([Ce,1,-1],[Ce,1,1]));for(var r=0;r<=e;r++){var i=r/e;a.push([pt,i,-1],[pt,i,1])}return n&&(a.push([Pe,0,-1],[Pe,0,1]),a.push([Pe,1,-1],[Pe,1,1])),{data:a,attributes:[{name:"a_zone",size:1,type:be},{name:"a_zoneT",size:1,type:be},{name:"a_side",size:1,type:be}],verticesPerEdge:a.length}}function aa(e,n,t,a){var r=Z([].concat(M(e),M(t))),i=Se(r),s=new Set(["u_matrix","u_sizeRatio","u_correctionRatio","u_zoomRatio","u_pixelRatio","u_cameraAngle","u_minEdgeThickness","u_pickingPadding","u_nodeDataTexture"]),o=new Set,l=[],_=function(u){!s.has(u.name)&&!o.has(u.name)&&(o.add(u.name),l.push("uniform ".concat(u.type," ").concat(u.name,";")))};e.forEach(function(d){return d.uniforms.forEach(_)}),n.forEach(function(d){return d.uniforms.forEach(_)}),t.forEach(function(d){return d.uniforms.forEach(_)});var b=a.map(function(d){var u=d.size===1?"float":"vec".concat(d.size);return"in ".concat(u," ").concat(d.name,";")}).join(`
`),T=n.map(function(d){return H(d.widthFactor)}).join(", "),S=wt(Math.max,Math,M(e.map(function(d){return d.minBodyLengthRatio||0}))),x=t.some(function(d){return d.needsNodeColors}),m=e.some(function(d){return d.needsNodeSize}),f=`#version 300 es

// Constant attributes (per vertex)
`.concat(b,`

// Per-edge attributes
// Edge data (source/target indices, thickness, extremity ratios, path/extremity IDs)
// is fetched from edge data texture via edge index
in float a_edgeIndex;   // Index into edge data texture
in vec4 a_color;        // Edge color
in vec4 a_id;           // Edge ID for picking
in float a_opacity;     // Edge opacity

// Standard uniforms
uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_zoomRatio;
uniform float u_pixelRatio;
uniform float u_cameraAngle;
uniform float u_minEdgeThickness;
#ifdef PICKING_MODE
uniform float u_pickingPadding;
#endif
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_edgeDataTexture;
uniform int u_edgeDataTextureWidth;
uniform sampler2D u_edgeFrameTexture;
uniform int u_edgeFrameTextureWidth;

// Edge path attribute texture uniforms
`).concat(i.uniformDeclarations,`

// Custom uniforms
`).concat(l.join(`
`),`

// Standard varyings
out vec4 v_color;
out float v_opacity;
out vec4 v_id;
out float v_thickness;       // Edge body thickness (in consistent units)
out float v_t;
out float v_tStart;
out float v_tEnd;
out float v_side;
out float v_antialiasingWidth;  // Anti-aliasing width (normalized: u_correctionRatio / thickness)
out vec2 v_source;
out vec2 v_target;
out float v_edgeLength;
`).concat(m?`
out float v_sourceNodeSize;  // Source node size (mirrored in labels/generator.ts as plain float)
out float v_targetNodeSize;  // Target node size (mirrored in labels/generator.ts as plain float)`:"",`
`).concat(x?`
out vec4 v_sourceColor;
out vec4 v_targetColor;`:"",`
// Zone varyings
out float v_zone;            // 0=tail, 1=body, 2=head
out float v_zoneT;           // Position within zone [0,1]
out float v_headLengthRatio; // Head length as ratio of thickness
out float v_tailLengthRatio; // Tail length as ratio of thickness
out float v_headWidthRatio;  // Head width factor
out float v_tailWidthRatio;  // Tail width factor

// Multi-path/extremity varyings
flat out int v_pathId;
flat out int v_headId;
flat out int v_tailId;

// Path/layer attribute varyings (fetched from edge attribute texture)
`).concat(i.vertexVaryingDeclarations,`

const float bias = 255.0 / 254.0;

// Width factor array for extremities (shared pool for head/tail)
const float EXTREMITY_WIDTH_FACTORS[`).concat(n.length,"] = float[](").concat(T,`);

// All path functions
`).concat(Ze(e),`

// Path selector functions
`).concat(Qe(e),`

// Node-data fetch helper (geometry texel of the two-texel node stride)
`).concat(ne,`
`).concat(x?un:"",`
// Per-edge clamp from the frame-pass (tStart, tEnd, straightenFactor, pathLength)
`).concat(ce,`

void main() {
  // Fetch edge data from edge texture (2 texels per edge)
  // Texel 0: sourceNodeIndex, targetNodeIndex, thickness, reserved
  // Texel 1: headLengthRatio, tailLengthRatio, pathId, (headId << 4) | tailId
  int edgeIdx = int(a_edgeIndex);

  // Hidden edges are flagged with a negative row by EdgeProgram.process(). Push
  // the whole primitive outside the clip volume: every vertex lands at the same
  // out-of-range position, so it is fully clipped and rasterizes nothing \u2014
  // neither to the frame buffer nor to the picking buffer.
  if (edgeIdx < 0) {
    gl_Position = vec4(2.0, 0.0, 0.0, 1.0);
    v_color = vec4(0.0);
    v_id = vec4(0.0);
    return;
  }

  int texel0Idx = edgeIdx * 2;
  int texel1Idx = edgeIdx * 2 + 1;
  ivec2 edgeTexCoord0 = ivec2(texel0Idx % u_edgeDataTextureWidth, texel0Idx / u_edgeDataTextureWidth);
  ivec2 edgeTexCoord1 = ivec2(texel1Idx % u_edgeDataTextureWidth, texel1Idx / u_edgeDataTextureWidth);
  vec4 edgeData0 = texelFetch(u_edgeDataTexture, edgeTexCoord0, 0);
  vec4 edgeData1 = texelFetch(u_edgeDataTexture, edgeTexCoord1, 0);

  // Unpack edge data
  int srcIdx = int(edgeData0.x);
  int tgtIdx = int(edgeData0.y);
  float a_thickness = edgeData0.z;
  // edgeData0.w is now reserved (curvature moved to path attribute texture)
  float a_headLengthRatio = edgeData1.x;
  float a_tailLengthRatio = edgeData1.y;
  int pathId = int(edgeData1.z);
  int extremityPacked = int(edgeData1.w);
  int headId = extremityPacked >> 4;
  int tailId = extremityPacked & 15;

  // Fetch path/layer attributes from edge attribute texture
`).concat(i.fetchCode,`

  // Assign path/layer attribute varyings
`).concat(i.varyingAssignments,`

  // Fetch source and target node geometry (texel 0 of the two-texel node stride)
  vec4 srcNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx);
  vec4 tgtNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx);

  vec2 a_source = srcNodeData.xy;
  vec2 a_target = tgtNodeData.xy;
`).concat(m?`
  // Assign node size varyings early (path functions like loops need them during clamping)
  v_sourceNodeSize = srcNodeData.z;
  v_targetNodeSize = tgtNodeData.z;`:"",`
`).concat(x?`
  v_sourceColor = readNodeColor(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx);
  v_targetColor = readNodeColor(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx);`:"",`

  // Convert thickness to WebGL units
  float minThickness = u_minEdgeThickness;
  float pixelsThickness = max(a_thickness, minThickness * u_sizeRatio);
  float webGLThickness = pixelsThickness * u_correctionRatio / u_sizeRatio;

  // Extremity parameters from ID lookups (shared pool)
  float headLengthRatio = a_headLengthRatio;
  float tailLengthRatio = a_tailLengthRatio;
  float headWidthFactor = EXTREMITY_WIDTH_FACTORS[headId];
  float tailWidthFactor = EXTREMITY_WIDTH_FACTORS[tailId];
  float minBodyLengthRatio = `).concat(H(S),`;

  // Per-edge values from the frame-pass texture (read by edge index).
  // tStart/tEnd are the ungated boundary clamps: re-apply the body's extremity
  // gating here (no extremity \u2192 body runs to the node center, 0/1).
  vec4 frameClamp = readFrameTexel(u_edgeFrameTexture, u_edgeFrameTextureWidth, edgeIdx);
  float tStart           = a_tailLengthRatio > 0.0 ? frameClamp.x : 0.0;
  float tEnd             = a_headLengthRatio > 0.0 ? frameClamp.y : 1.0;
  float straightenFactor = frameClamp.z;
  float pathLength       = frameClamp.w;

  // Anti-aliasing width (~1 pixel, normalized by thickness)
  float antialiasingWidth = u_correctionRatio / webGLThickness;

  float visibleLength = pathLength * (tEnd - tStart);

  // Compute extremity lengths in world units
  float headLength = headLengthRatio * webGLThickness;
  float tailLength = tailLengthRatio * webGLThickness;
  float minBodyLength = minBodyLengthRatio * webGLThickness;

  // Handle short edges: scale down extremities if needed
  float totalNeededLength = headLength + tailLength + minBodyLength;
  float extremityScale = 1.0;
  if (totalNeededLength > visibleLength && totalNeededLength > 0.0001) {
    extremityScale = visibleLength / totalNeededLength;
    headLength *= extremityScale;
    tailLength *= extremityScale;
  }

  // Convert lengths to t-values
  float headLengthT = pathLength > 0.0001 ? headLength / pathLength : 0.0;
  float tailLengthT = pathLength > 0.0001 ? tailLength / pathLength : 0.0;

  // Zone boundaries in t-space
  float tTailEnd = tStart + tailLengthT;
  float tHeadStart = tEnd - headLengthT;

  // Ensure body has non-negative length
  if (tTailEnd > tHeadStart) {
    float mid = (tStart + tEnd) * 0.5;
    tTailEnd = mid;
    tHeadStart = mid;
  }

  // Convert to webGL units for geometry expansion
  float aaWidthWebGL = antialiasingWidth * webGLThickness;

  // Extra geometry width for picking padding (0 in visual mode)
  #ifdef PICKING_MODE
    float pickingPaddingWebGL = u_pickingPadding * u_correctionRatio;
  #else
    float pickingPaddingWebGL = 0.0;
  #endif

  // Straight-line direction and normal (for blending when straightenFactor > 0)
  vec2 straightDir = length(a_target - a_source) > 0.0001
    ? normalize(a_target - a_source) : vec2(1.0, 0.0);
  vec2 straightNormal = vec2(-straightDir.y, straightDir.x);

  // Zone-based vertex processing using path selectors
  vec2 position;
  vec2 normal;
  float t;
  float zone = a_zone;
  float zoneT = a_zoneT;
  float side = a_side;

  // Scaled extremity width factors (geometry must be at least as wide as body)
  float scaledTailWidth = max(tailWidthFactor * extremityScale, 1.0);
  float scaledHeadWidth = max(headWidthFactor * extremityScale, 1.0);

  if (zone < 0.5) {
    // TAIL ZONE: rectangular quad with scaled width
    vec2 tang = queryPathTangent(pathId, tTailEnd, a_source, a_target);
    normal = vec2(-tang.y, tang.x);
    vec2 centerPos = mix(queryPathPosition(pathId, tStart, a_source, a_target),
                         queryPathPosition(pathId, tTailEnd, a_source, a_target), zoneT);
    float halfWidth = webGLThickness * scaledTailWidth * 0.5 + aaWidthWebGL + pickingPaddingWebGL;
    position = centerPos + normal * side * halfWidth;
    t = mix(tStart, tTailEnd, zoneT);

  } else if (zone < 1.5) {
    // BODY ZONE: follows path curvature with width = 1.0
    t = mix(tTailEnd, tHeadStart, zoneT);
    normal = queryPathNormal(pathId, t, a_source, a_target);
    float halfWidth = webGLThickness * 0.5 + aaWidthWebGL + pickingPaddingWebGL;
    position = queryPathPosition(pathId, t, a_source, a_target) + normal * side * halfWidth;

  } else {
    // HEAD ZONE: rectangular quad with scaled width
    vec2 tang = queryPathTangent(pathId, tHeadStart, a_source, a_target);
    normal = vec2(-tang.y, tang.x);
    vec2 centerPos = mix(queryPathPosition(pathId, tHeadStart, a_source, a_target),
                         queryPathPosition(pathId, tEnd, a_source, a_target), zoneT);
    float halfWidth = webGLThickness * scaledHeadWidth * 0.5 + aaWidthWebGL + pickingPaddingWebGL;
    position = centerPos + normal * side * halfWidth;
    t = mix(tHeadStart, tEnd, zoneT);
  }

  // Blend toward straight line based on path twist in extremity zones
  if (straightenFactor > 0.001) {
    float zoneWidth = zone < 0.5 ? webGLThickness * scaledTailWidth * 0.5 + aaWidthWebGL + pickingPaddingWebGL :
                      zone < 1.5 ? webGLThickness * 0.5 + aaWidthWebGL + pickingPaddingWebGL :
                      webGLThickness * scaledHeadWidth * 0.5 + aaWidthWebGL + pickingPaddingWebGL;
    vec2 straightPos = mix(a_source, a_target, t) + straightNormal * side * zoneWidth;
    position = mix(position, straightPos, straightenFactor);
  }

  gl_Position = vec4((u_matrix * vec3(position, 1.0)).xy, 0.0, 1.0);

  // Pass varyings to fragment shader
  v_color = a_color;
  v_color.a *= bias;
  v_opacity = a_opacity;
  v_id = a_id;
  v_thickness = webGLThickness;
  v_t = t;
  v_tStart = tStart;
  v_tEnd = tEnd;
  v_side = side;
  v_antialiasingWidth = antialiasingWidth;
  v_source = a_source;
  v_target = a_target;
  v_edgeLength = pathLength;

  // Zone varyings
  v_zone = zone;
  v_zoneT = zoneT;
  v_headLengthRatio = headLengthRatio * extremityScale;
  v_tailLengthRatio = tailLengthRatio * extremityScale;
  // Scale extremity width proportionally with length when crushed
  v_headWidthRatio = headWidthFactor * extremityScale;
  v_tailWidthRatio = tailWidthFactor * extremityScale;

  // Multi-path varyings
  v_pathId = pathId;
  v_headId = headId;
  v_tailId = tailId;
}
`);return f}function ra(e,n,t,a){var r=Z([].concat(M(e),M(t))),i=Se(r),s=new Set(["u_matrix","u_sizeRatio","u_correctionRatio","u_zoomRatio","u_pixelRatio","u_cameraAngle","u_minEdgeThickness","u_pickingPadding"]),o=new Set,l=[],_=function(c){!s.has(c.name)&&!o.has(c.name)&&(o.add(c.name),l.push("uniform ".concat(c.type," ").concat(c.name,";")))};e.forEach(function(u){return u.uniforms.forEach(_)}),n.forEach(function(u){return u.uniforms.forEach(_)}),t.forEach(function(u){return u.uniforms.forEach(_)});var b=n.map(function(u){var c;return H((c=u.baseRatio)!==null&&c!==void 0?c:.5)}).join(", "),T=function(c){var v,p;return n.length>1?"EXTREMITY_BASE_RATIOS[".concat(c,"]"):H((v=(p=n[0])===null||p===void 0?void 0:p.baseRatio)!==null&&v!==void 0?v:.5)},S=n.some(function(u){return ee(u.length)?!0:u.length>0}),x=t.some(function(u){return u.needsNodeColors}),m=e.some(function(u){return u.needsNodeSize}),f=t.map(function(u,c){return"  // Layer ".concat(c+1,": ").concat(u.name,`
  color = blendOver(color, layer_`).concat(u.name,"(context));")}).join(`

`),d=`#version 300 es
precision highp float;

// Standard varyings
in vec4 v_color;
in float v_opacity;
in vec4 v_id;
in float v_thickness;       // Edge body thickness
in float v_t;
in float v_tStart;
in float v_tEnd;
in float v_side;
in float v_antialiasingWidth;  // Anti-aliasing width (normalized: u_correctionRatio / thickness)
in vec2 v_source;
in vec2 v_target;
in float v_edgeLength;
`.concat(m?`
in float v_sourceNodeSize;   // Source node size (mirrored in labels/generator.ts as plain float)
in float v_targetNodeSize;   // Target node size (mirrored in labels/generator.ts as plain float)`:"",`
`).concat(x?`
in vec4 v_sourceColor;
in vec4 v_targetColor;`:"",`
// Zone varyings
in float v_zone;            // 0=tail, 1=body, 2=head
in float v_zoneT;           // Position within zone [0,1]
in float v_headLengthRatio; // Head length as ratio of thickness (scaled for short edges)
in float v_tailLengthRatio; // Tail length as ratio of thickness (scaled for short edges)
in float v_headWidthRatio;  // Head width factor
in float v_tailWidthRatio;  // Tail width factor

// Multi-path/extremity varyings
flat in int v_pathId;
flat in int v_headId;
flat in int v_tailId;

// Path/layer attribute varyings (from vertex shader texture fetch)
`).concat(i.fragmentVaryingDeclarations,`

// Standard uniforms (needed by some path types)
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_cameraAngle;
#ifdef PICKING_MODE
uniform float u_pickingPadding;
#endif

// Custom uniforms
`).concat(l.join(`
`),`

// Fragment output (single target - picking handled via separate pass)
out vec4 fragColor;

`).concat(n.length>1?`// Base ratio array for extremities (shared pool for head/tail)
const float EXTREMITY_BASE_RATIOS[`.concat(n.length,"] = float[](").concat(b,");"):"",`

// EdgeContext struct
struct EdgeContext {
  float t;                   // Position along path [0, 1]
  float sdf;                 // Signed distance from centerline
  vec2 position;             // World position
  vec2 tangent;              // Path tangent
  vec2 normal;               // Path normal
  float thickness;           // Edge thickness
  float aaWidth;             // Anti-aliasing width
  float edgeLength;          // Total path length
  float tStart;              // Clamped start t
  float tEnd;                // Clamped end t
  float distanceFromSource;  // Arc distance from source
  float distanceToTarget;    // Arc distance to target
};

EdgeContext context;

// Alpha "over" compositing for layer blending
vec4 blendOver(vec4 bg, vec4 fg) {
  float a = fg.a;
  return vec4(mix(bg.rgb, fg.rgb, a), bg.a + a * (1.0 - bg.a));
}

// All path functions
`).concat(Ze(e),`

// Path selector functions
`).concat(Qe(e),`

// All extremity functions
`).concat(Kn(n),`

// Extremity SDF selector (shared pool for head/tail)
`).concat(Jn(n),`

// Layer functions
`).concat(t.map(function(u){return u.glsl}).join(`

`),`

// Helper: Compute arc length using path selector
float computeArcLengthMulti(int pathId, float t0, float t1, vec2 source, vec2 target, int samples) {
  float arcLen = 0.0;
  vec2 prev = queryPathPosition(pathId, t0, source, target);
  for (int i = 1; i <= samples; i++) {
    float t = t0 + (t1 - t0) * float(i) / float(samples);
    vec2 curr = queryPathPosition(pathId, t, source, target);
    arcLen += length(curr - prev);
    prev = curr;
  }
  return arcLen;
}

void main() {
  // Compute normalized t within visible edge (0 = start, 1 = end)
  float tNorm = (v_t - v_tStart) / max(v_tEnd - v_tStart, 0.0001);

  // Edge body half-thickness
  float halfThickness = v_thickness * 0.5;

  // Convert normalized AA width to webGL units (~1 pixel)
  float aaWidthWebGL = v_antialiasingWidth * v_thickness;

  // Distance from centerline based on v_side interpolation
  float zoneWidthFactor = v_zone < 0.5 ? v_tailWidthRatio :
                          v_zone < 1.5 ? 1.0 :
                          v_headWidthRatio;
  // In PICKING_MODE, inflate halfGeometryWidth to match the inflated vertex geometry
  #ifdef PICKING_MODE
    float halfGeometryWidth = halfThickness * zoneWidthFactor + aaWidthWebGL + u_pickingPadding * aaWidthWebGL;
  #else
    float halfGeometryWidth = halfThickness * zoneWidthFactor + aaWidthWebGL;
  #endif
  float distFromCenter = abs(v_side) * halfGeometryWidth;

  // Populate EdgeContext (for layer functions)
  context.t = tNorm;
  context.sdf = distFromCenter - halfThickness;
  context.position = queryPathPosition(v_pathId, v_t, v_source, v_target);
  context.tangent = queryPathTangent(v_pathId, v_t, v_source, v_target);
  context.normal = vec2(-context.tangent.y, context.tangent.x);
  context.thickness = v_thickness;
  context.aaWidth = aaWidthWebGL;
  context.edgeLength = v_edgeLength;
  context.tStart = v_tStart;
  context.tEnd = v_tEnd;

  // Compute arc distances
  float visibleLength = v_edgeLength * (v_tEnd - v_tStart);
  float pathT = v_t;
  float pathTNorm = tNorm;
`).concat(e.every(function(u){return u.linearParameterization})?`  // All paths have linear parameterization: t maps directly to arc distance
  context.distanceFromSource = pathTNorm * visibleLength;
  context.distanceToTarget = (1.0 - pathTNorm) * visibleLength;`:e.every(function(u){return!u.linearParameterization})?`  // No paths have linear parameterization: use numerical integration
  context.distanceFromSource = computeArcLengthMulti(v_pathId, v_tStart, pathT, v_source, v_target, 16);
  context.distanceToTarget = computeArcLengthMulti(v_pathId, pathT, v_tEnd, v_source, v_target, 16);`:`  // Mixed parameterization: use analytical for linear paths, numerical for others
  if (`.concat(e.filter(function(u){return u.linearParameterization}).map(function(u){return"v_pathId == ".concat(e.indexOf(u))}).join(" || "),`) {
    context.distanceFromSource = pathTNorm * visibleLength;
    context.distanceToTarget = (1.0 - pathTNorm) * visibleLength;
  } else {
    context.distanceFromSource = computeArcLengthMulti(v_pathId, v_tStart, pathT, v_source, v_target, 16);
    context.distanceToTarget = computeArcLengthMulti(v_pathId, pathT, v_tEnd, v_source, v_target, 16);
  }`),`

  // Compute SDF based on zone using extremity selector (shared pool)
  float bodySDF = distFromCenter - halfThickness;
  float finalSDF;

`).concat(S?`  // Base ratios, from baseRatioLookup
  float headBaseRatio = `.concat(T("v_headId"),`;
  float tailBaseRatio = `).concat(T("v_tailId"),`;

  if (v_zone < 0.5) {
    // TAIL ZONE: v_zoneT goes 0 (tip) to 1 (base)
    vec2 uv = vec2((1.0 - v_zoneT) * v_tailLengthRatio, v_side * v_tailWidthRatio * 0.5);
    float tailSDF = queryExtremitySDF(v_tailId, uv, v_tailLengthRatio, v_tailWidthRatio) * v_thickness;

    // Apply union only near base (v_zoneT > 1 - baseRatio)
    if (v_zoneT > 1.0 - tailBaseRatio) {
      finalSDF = min(tailSDF, bodySDF);
    } else {
      finalSDF = tailSDF;
    }
  } else if (v_zone < 1.5) {
    // BODY ZONE: distance from centerline
    finalSDF = bodySDF;
  } else {
    // HEAD ZONE: v_zoneT goes 0 (base) to 1 (tip)
    vec2 uv = vec2(v_zoneT * v_headLengthRatio, v_side * v_headWidthRatio * 0.5);
    float headSDF = queryExtremitySDF(v_headId, uv, v_headLengthRatio, v_headWidthRatio) * v_thickness;

    // Apply union only near base (v_zoneT < baseRatio)
    if (v_zoneT < headBaseRatio) {
      finalSDF = min(headSDF, bodySDF);
    } else {
      finalSDF = headSDF;
    }
  }`):`  // No extremity draws tail/head geometry, so every vertex is body zone.
  finalSDF = bodySDF;`,`

  #ifdef PICKING_MODE
    // Picking pass: output edge ID for pixels within the picking area
    if (finalSDF > u_pickingPadding * aaWidthWebGL) discard;
    fragColor = v_id;
  #else
`).concat(a?`    // Visual pass: anti-aliased edge with layers, edge opacity applied once
    float alpha = smoothstep(aaWidthWebGL, -aaWidthWebGL, finalSDF) * v_opacity;`:`    // Visual pass: hard-edged (no anti-aliasing gradient) edge with layers, edge opacity applied once
    float alpha = (finalSDF < 0.0 ? 1.0 : 0.0) * v_opacity;`,`
    if (alpha < 0.01) discard;

    // Apply layers sequentially with "over" compositing
    vec4 color = vec4(0.0);

`).concat(f,`

    // Mix with transparent to fade both color AND alpha (pre-multiplied alpha for correct blending)
    fragColor = mix(vec4(0.0), color, alpha);
  #endif
}
`);return d}function ia(e,n,t){var a=ee(n.length)?!0:n.length>0,r=ee(t.length)?!0:t.length>0;if(e.generateConstantData){var i=e.generateConstantData();return{data:i.data,attributes:i.attributes,verticesPerEdge:i.verticesPerEdge}}return na(e.segments,a,r)}function _t(e){var n,t=Mt(e),a=t.paths,r=t.extremities,i=t.layers,s=(n=e.antialias)!==null&&n!==void 0?n:!0,o=new Map,l=new Map,_=new Map,b=O(a),T;try{for(b.s();!(T=b.n()).done;){var S=T.value,x=O(r),m;try{for(x.s();!(m=x.n()).done;){var f=m.value,d=O(r),u;try{for(d.s();!(u=d.n()).done;){var c=u.value,v="".concat(S.name,":").concat(f.name,":").concat(c.name),p=ia(S,f,c);o.set(v,p.verticesPerEdge),l.set(v,p.data);var h=O(p.attributes),g;try{for(h.s();!(g=h.n()).done;){var E=g.value;_.has(E.name)||_.set(E.name,E)}}catch(U){h.e(U)}finally{h.f()}}}catch(U){d.e(U)}finally{d.f()}}}catch(U){x.e(U)}finally{x.f()}}}catch(U){b.e(U)}finally{b.f()}var R=Array.from(_.values()),z={};R.forEach(function(U,Y){z[U.name]=Y});var A=0,I="",y=O(o),N;try{for(y.s();!(N=y.n()).done;){var D=Q(N.value,2),C=D[0],W=D[1];W>A&&(A=W,I=C)}}catch(U){y.e(U)}finally{y.f()}var F=l.get(I)||[],w=I.split(":"),L=Q(w,1),k=L[0],B=a.find(function(U){return U.name===k}),G=[];B!=null&&B.generateConstantData?G=B.generateConstantData().attributes:G=[{name:"a_zone"},{name:"a_zoneT"},{name:"a_side"}];var j=F.map(function(U){var Y=new Array(R.length).fill(0);return G.forEach(function(we,oe){var he=z[we.name];he!==void 0&&oe<U.length&&(Y[he]=U[oe])}),Y});return{vertexShader:aa(a,r,i,R),fragmentShader:ra(a,r,i,s),uniforms:$n(a,r,i),attributes:oa(),verticesPerEdge:A,constantData:j,constantAttributes:R,vertexCountsPerCombination:o,constantDataPerCombination:l}}function oa(e,n,t){return[{name:"a_edgeIndex",size:1,type:be},{name:"a_color",size:4,type:mt,normalized:!0},{name:"a_id",size:4,type:mt,normalized:!0},{name:"a_opacity",size:1,type:be}]}var la=`#version 300 es
precision highp float;

in vec4 v_clamp;

// RGBA32F target: stores (tStart, tEnd, straightenFactor, pathLength).
out vec4 fragColor;

void main() {
  fragColor = v_clamp;
}
`,sa=(function(){function e(n,t){q(this,e),P(this,"uniformLocations",{});var a=t.paths,r=t.extremities,i=t.layers,s=t.nodeShapes,o=t.nodeLayers;this.gl=n,this.hasAttributeData=Z([].concat(M(a),M(i))).floatsPerItem>0,this.hasNodeAttributeData=Object.keys(fe(s,o).offsets).length>0,this.vertexShader=Ue(n,ta(a,r,i,s,o)),this.fragmentShader=He(n,la),this.program=Ve(n,[this.vertexShader,this.fragmentShader]);var l=new Set;this.customUniforms=[];for(var _=0,b=[].concat(M(a),M(r));_<b.length;_++){var T=b[_],S=O(T.uniforms),x;try{for(S.s();!(x=S.n()).done;){var m=x.value;l.has(m.name)||(l.add(m.name),this.customUniforms.push(m))}}catch(v){S.e(v)}finally{S.f()}}var f=["u_sizeRatio","u_correctionRatio","u_cameraAngle","u_minEdgeThickness","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_edgeDataTexture","u_edgeDataTextureWidth","u_edgeAttributeTexture","u_edgeAttributeTextureWidth","u_edgeAttributeTexelsPerEdge","u_layerAttributeTexture","u_layerAttributeTextureWidth","u_layerAttributeTexelsPerNode","u_frameTextureWidth","u_frameTextureHeight"].concat(M(this.customUniforms.map(function(v){return v.name}))),d=O(f),u;try{for(d.s();!(u=d.n()).done;){var c=u.value;this.uniformLocations[c]=n.getUniformLocation(this.program,c)}}catch(v){d.e(v)}finally{d.f()}this.vao=n.createVertexArray()}return X(e,[{key:"run",value:function(t,a,r,i,s){if(r!==0){var o=this.gl,l=this.uniformLocations;o.useProgram(this.program),o.bindVertexArray(this.vao),l.u_sizeRatio&&o.uniform1f(l.u_sizeRatio,t.sizeRatio),l.u_correctionRatio&&o.uniform1f(l.u_correctionRatio,t.correctionRatio),l.u_cameraAngle&&o.uniform1f(l.u_cameraAngle,t.cameraAngle),l.u_minEdgeThickness&&o.uniform1f(l.u_minEdgeThickness,t.minEdgeThickness),l.u_nodeDataTexture&&o.uniform1i(l.u_nodeDataTexture,t.nodeDataTextureUnit),l.u_nodeDataTextureWidth&&o.uniform1i(l.u_nodeDataTextureWidth,t.nodeDataTextureWidth),l.u_minNodeSize&&o.uniform1f(l.u_minNodeSize,t.minNodeSize*t.sizeRatio),l.u_edgeDataTexture&&o.uniform1i(l.u_edgeDataTexture,t.edgeDataTextureUnit),l.u_edgeDataTextureWidth&&o.uniform1i(l.u_edgeDataTextureWidth,t.edgeDataTextureWidth),l.u_frameTextureWidth&&o.uniform1f(l.u_frameTextureWidth,a.getTextureWidth()),l.u_frameTextureHeight&&o.uniform1f(l.u_frameTextureHeight,a.getTextureHeight()),this.hasAttributeData&&i&&(i.bind(ie),l.u_edgeAttributeTexture&&o.uniform1i(l.u_edgeAttributeTexture,ie),l.u_edgeAttributeTextureWidth&&o.uniform1i(l.u_edgeAttributeTextureWidth,i.getTextureWidth()),l.u_edgeAttributeTexelsPerEdge&&o.uniform1i(l.u_edgeAttributeTexelsPerEdge,i.getTexelsPerItem())),this.hasNodeAttributeData&&s&&(s.bind(re),l.u_layerAttributeTexture&&o.uniform1i(l.u_layerAttributeTexture,re),l.u_layerAttributeTextureWidth&&o.uniform1i(l.u_layerAttributeTextureWidth,s.getTextureWidth()),l.u_layerAttributeTexelsPerNode&&o.uniform1i(l.u_layerAttributeTexelsPerNode,s.getTexelsPerItem()));var _=O(this.customUniforms),b;try{for(_.s();!(b=_.n()).done;){var T=b.value;$e(o,this.uniformLocations[T.name],T)}}catch(S){_.e(S)}finally{_.f()}a.bindAsRenderTarget(),o.disable(o.BLEND),o.disable(o.DEPTH_TEST),o.drawArrays(o.POINTS,0,r),o.bindFramebuffer(o.FRAMEBUFFER,null),o.bindVertexArray(null)}}},{key:"kill",value:function(){var t=this.gl;t.deleteProgram(this.program),t.deleteShader(this.vertexShader),t.deleteShader(this.fragmentShader),t.deleteVertexArray(this.vao)}}])})();function _e(e,n,t,a,r,i){if(e.length===1)return"".concat(a," ").concat(n,"(int pathId, ").concat(r,`) {
  return path_`).concat(e[0].name,"_").concat(t,"(").concat(i,`);
}`);var s=e.map(function(o,l){return"    case ".concat(l,": return path_").concat(o.name,"_").concat(t,"(").concat(i,");")}).join(`
`);return"".concat(a," ").concat(n,"(int pathId, ").concat(r,`) {
  switch (pathId) {
`).concat(s,`
    default: return path_`).concat(e[0].name,"_").concat(t,"(").concat(i,`);
  }
}`)}var ua=`
vec3 computeEdgeLabelBodyBounds(
  float tStart, float tEnd, float pathLength,
  float webGLThickness, float headLengthRatio, float tailLengthRatio
) {
  float visibleLength = pathLength * (tEnd - tStart);

  float headLength = headLengthRatio * webGLThickness;
  float tailLength = tailLengthRatio * webGLThickness;
  float totalNeededLength = headLength + tailLength;
  if (totalNeededLength > visibleLength && totalNeededLength > 0.0001) {
    float extremityScale = visibleLength / totalNeededLength;
    headLength *= extremityScale;
    tailLength *= extremityScale;
  }

  float bodyStartDist = tStart * pathLength + tailLength;
  float bodyEndDist = tEnd * pathLength - headLength;
  return vec3(bodyStartDist, bodyEndDist, max(bodyEndDist - bodyStartDist, 0.0));
}
`;function da(e,n){var t=H(e),a=H(n);return`
float computeEdgeLabelAlpha(float bodyLength, float textWidthWebGL) {
  float ratio = textWidthWebGL > 0.0001 ? min(bodyLength / textWidthWebGL, 1.0) : 1.0;
  if (ratio < `.concat(t,`) return 0.0;
  if (ratio < `).concat(a,") return (ratio - ").concat(t,") / (").concat(a," - ").concat(t,`);
  return 1.0;
}
`)}var ca=`
float computeEdgeLabelScreenDir(int pathId, float t, vec2 source, vec2 target, mat3 matrix) {
  vec2 tangent = queryPathTangent(pathId, t, source, target);
  return (matrix * vec3(tangent, 0.0)).x < 0.0 ? -1.0 : 1.0;
}
`,fa=`
float computeEdgeLabelPerpOffset(
  float positionMode,
  float halfThickness, float marginWebGL, float halfTextHeight,
  float readingSign, float screenDir
) {
  float magnitude = halfThickness + marginWebGL + halfTextHeight;
  if (positionMode == 1.0) return magnitude * readingSign;
  if (positionMode == 2.0) return -magnitude * readingSign;
  if (positionMode == 3.0) return magnitude * screenDir;
  return 0.0;
}
`;function Gt(e){var n=e.paths,t=e.minVisibilityThreshold,a=e.fullVisibilityThreshold,r=n.some(function(o){return o.hasSharpCorners}),i=n.map(function(o){return"// --- Path: ".concat(o.name,` ---
`).concat(o.glsl,`

// Tangent/normal functions: analytical if provided, otherwise numerical
`).concat(o.analyticalTangentGlsl||Wt(o.name),`

// Auto-generated fallbacks for any missing path functions
`).concat(kt(o.name,o.glsl),`

// Corner skip helpers (for paths with sharp corners like step/taxi)
`).concat(o.cornerSkipGlsl||"",`
`)}).join(`
`),s=r?`// Corner function selectors (only some paths have sharp corners)
vec2 queryGetCornerTs(int pathId, vec2 source, vec2 target) {
  switch (pathId) {
`.concat(n.map(function(o,l){return o.hasSharpCorners?"    case ".concat(l,": return path_").concat(o.name,"_getCornerTs(source, target);"):"    case ".concat(l,": return vec2(-1.0, -1.0); // No corners for ").concat(o.name)}).join(`
`),`
    default: return vec2(-1.0, -1.0);
  }
}

vec2 queryGetCornerConcavity(int pathId, vec2 source, vec2 target, float perpOffset) {
  switch (pathId) {
`).concat(n.map(function(o,l){return o.hasSharpCorners?"    case ".concat(l,": return path_").concat(o.name,"_getCornerConcavity(source, target, perpOffset);"):"    case ".concat(l,": return vec2(0.0, 0.0); // No corners for ").concat(o.name)}).join(`
`),`
    default: return vec2(0.0, 0.0);
  }
}`):"";return`
// ============================================================================
// Node data fetch (geometry texel) and per-edge clamp fetch (edge-frame texture)
// ============================================================================

`.concat(ne,`
`).concat(ce,`

// ============================================================================
// Path Functions (one block per path)
// ============================================================================

`).concat(i,`

// ============================================================================
// Path Query Selectors (dispatch by pathId)
// ============================================================================

`).concat(_e(n,"queryPathPosition","position","vec2","float t, vec2 source, vec2 target","t, source, target"),`

`).concat(_e(n,"queryPathTangent","tangent","vec2","float t, vec2 source, vec2 target","t, source, target"),`

`).concat(_e(n,"queryPathNormal","normal","vec2","float t, vec2 source, vec2 target","t, source, target"),`

`).concat(_e(n,"queryPathLength","length","float","vec2 source, vec2 target","source, target"),`

`).concat(_e(n,"queryPathTAtDistance","t_at_distance","float","float dist, vec2 source, vec2 target","dist, source, target"),`

`).concat(s,`

// ============================================================================
// Shared helpers (body bounds, alpha ramp, screen direction, perpendicular offset)
// ============================================================================

`).concat(ua,`
`).concat(da(t,a),`
`).concat(ca,`
`).concat(fa,`
`)}var ha=J.fontSize,ga=new Map,Bt=24,xt=(Bt+1)*2;function va(e){var n=e.paths,t=e.fontSizeMode,a=e.headLengthRatio,r=e.tailLengthRatio,i=e.minVisibilityThreshold,s=e.fullVisibilityThreshold,o=e.keepUpright,l=t==="scaled",_=me(),b=Z([].concat(M(n),[_])),T=Se(b),S=`#version 300 es

// Per-instance attributes
in float a_edgeIndex;
in float a_edgeAttrIndex;
in float a_baseFontSize;
in float a_totalTextWidth;
in float a_positionMode;
in float a_margin;
in float a_padding;
in vec4 a_color;
in vec4 a_id;

// Per-vertex (constant) attribute: strip vertex index
in float a_vertexIndex;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_pixelRatio;
uniform float u_cameraAngle;
uniform vec2 u_resolution;
uniform sampler2D u_nodeDataTexture;
uniform int u_nodeDataTextureWidth;
uniform sampler2D u_edgeDataTexture;
uniform int u_edgeDataTextureWidth;
uniform sampler2D u_edgeFrameTexture; // Per-edge clamp (tStart, tEnd, straightenFactor, pathLength)
uniform int u_edgeFrameTextureWidth;
`.concat(l?"uniform float u_zoomSizeRatio;":"",`

`).concat(T.uniformDeclarations,`

out vec4 v_color;
out vec4 v_id;
out float v_alphaModifier;

const float ATLAS_FONT_SIZE = `).concat(H(ha),`;
const float HEAD_RATIO = `).concat(H(a),`;
const float TAIL_RATIO = `).concat(H(r),`;
const int RIBBON_SEGMENTS = `).concat(Bt,`;

// Path attribute varyings (declared as plain locals since this shader has no FS inputs for them)
`).concat(T.vertexVaryingDeclarations.replace(/out /g,""),`

// Node size variables used by some path functions (self-loops, etc.)
float v_sourceNodeSize;
float v_targetNodeSize;

// Shared preamble: shape SDFs, path functions + selectors, clamp, helpers.
`).concat(Gt({paths:n,minVisibilityThreshold:i,fullVisibilityThreshold:s}),`

void main() {
  int vIdx = int(a_vertexIndex);
  int pairIdx = vIdx / 2;
  int side = vIdx - pairIdx * 2; // 0 = left/bottom, 1 = right/top

  // --- Fetch edge data (2 texels per edge) ---
  int edgeIdx = int(a_edgeIndex);
  int texel0Idx = edgeIdx * 2;
  int texel1Idx = edgeIdx * 2 + 1;
  ivec2 e0 = ivec2(texel0Idx % u_edgeDataTextureWidth, texel0Idx / u_edgeDataTextureWidth);
  ivec2 e1 = ivec2(texel1Idx % u_edgeDataTextureWidth, texel1Idx / u_edgeDataTextureWidth);
  vec4 edgeData0 = texelFetch(u_edgeDataTexture, e0, 0);
  vec4 edgeData1 = texelFetch(u_edgeDataTexture, e1, 0);

  int srcIdx = int(edgeData0.x);
  int tgtIdx = int(edgeData0.y);
  float thickness = edgeData0.z;
  int pathId = int(edgeData1.z);

  // --- Fetch path attributes (curvature, etc.) ---
  {
    int edgeIdx = int(a_edgeAttrIndex);
`).concat(T.fetchCode,`
`).concat(T.varyingAssignments,`
  }

  // --- Fetch node data: geometry (texel 0) + rotation flags (texel 1) ---
  vec4 srcN = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx);
  vec4 tgtN = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx);

  vec2 source = srcN.xy;
  vec2 target = tgtN.xy;
  float sourceSize = srcN.z;
  float targetSize = tgtN.z;
  v_sourceNodeSize = sourceSize;
  v_targetNodeSize = targetSize;

  // --- Pixel-to-graph and label-size-to-graph conversions ---
  float matrixScaleX = length(vec2(u_matrix[0][0], u_matrix[1][0]));
  float pixelToGraph = 2.0 / (matrixScaleX * u_resolution.x);
  // Label sizes are in pixels, and scaled ones follow the zoom.
  float sizeToGraph = `).concat(l?"pixelToGraph * u_zoomSizeRatio":"pixelToGraph",`;

  float webGLThickness = thickness * u_correctionRatio / u_sizeRatio;

  // --- Body bounds (shared with edge label shader) ---
  vec4 edgeClamp = readFrameTexel(u_edgeFrameTexture, u_edgeFrameTextureWidth, edgeIdx);
  vec3 bodyBounds = computeEdgeLabelBodyBounds(
    edgeClamp.x, edgeClamp.y, edgeClamp.w,
    webGLThickness, HEAD_RATIO, TAIL_RATIO
  );
  float bodyStartDist = bodyBounds.x;
  float bodyEndDist = bodyBounds.y;
  float bodyLength = bodyBounds.z;

  // --- Text dimensions ---
  float baseFontSize = a_baseFontSize;
  float textWidthWebGL = a_totalTextWidth * baseFontSize / ATLAS_FONT_SIZE * sizeToGraph;
  float halfTextHeight = baseFontSize * 0.35 * sizeToGraph;
  float marginWebGL = a_margin * sizeToGraph;
  float paddingWebGL = a_padding * pixelToGraph;

  // --- Alpha modifier (shared with edge label shader) ---
  float alphaModifier = computeEdgeLabelAlpha(bodyLength, textWidthWebGL);
  if (alphaModifier <= 0.0 || textWidthWebGL <= 0.0) {
    gl_Position = vec4(2.0, 0.0, 0.0, 1.0);
    v_color = vec4(0.0);
    v_id = vec4(0.0);
    v_alphaModifier = 0.0;
    return;
  }

  // --- Perpendicular offset (shared with edge label shader) ---
  float bodyCenterDist = (bodyStartDist + bodyEndDist) * 0.5;
  float centerT = queryPathTAtDistance(pathId, bodyCenterDist, source, target);
  float screenDir = computeEdgeLabelScreenDir(pathId, centerT, source, target, u_matrix);
  float readingSign = `).concat(o?"screenDir":"1.0",`;
  float halfThickness = webGLThickness * 0.5;
  float perpOffset = computeEdgeLabelPerpOffset(
    a_positionMode, halfThickness, marginWebGL, halfTextHeight, readingSign, screenDir
  );

  // --- Ribbon span (clipped to body) ---
  float halfTextWebGL = textWidthWebGL * 0.5;
  float labelStartDist = max(bodyCenterDist - halfTextWebGL, bodyStartDist);
  float labelEndDist = min(bodyCenterDist + halfTextWebGL, bodyEndDist);

  // Sample centerline at this pair, then apply perpendicular offset.
  // The ribbon follows the centerline path (simple & robust); for curved edges
  // this closely matches the offset path the characters sit on.
  float u = float(pairIdx) / float(RIBBON_SEGMENTS);
  float arcDist = mix(labelStartDist, labelEndDist, u);
  float t = queryPathTAtDistance(pathId, arcDist, source, target);
  vec2 pos = queryPathPosition(pathId, t, source, target);
  vec2 tan = queryPathTangent(pathId, t, source, target);
  vec2 perp = vec2(-tan.y, tan.x);

  vec2 centerPos = pos + perp * perpOffset;

  float halfRibbon = halfTextHeight + paddingWebGL;
  float sideSign = side == 0 ? -1.0 : 1.0;
  vec2 ribbonPos = centerPos + perp * (sideSign * halfRibbon);

  vec3 clipPos = u_matrix * vec3(ribbonPos, 1.0);
  gl_Position = vec4(clipPos.xy, 0.0, 1.0);

  v_color = a_color;
  v_id = a_id;
  v_alphaModifier = alphaModifier;
}
`);return S}var ma=`#version 300 es
precision highp float;

in vec4 v_color;
in vec4 v_id;
in float v_alphaModifier;

out vec4 fragColor;

void main() {
#ifdef PICKING_MODE
  if (v_alphaModifier <= 0.0) discard;
  fragColor = v_id;
#else
  float alpha = v_color.a * v_alphaModifier;
  if (alpha <= 0.0) discard;
  fragColor = vec4(v_color.rgb * alpha, alpha);
#endif
}
`;function pa(e,n,t,a){var r=a.shaderConfig,i=r.paths,s=r.fontSizeMode;if(i.length===0)throw new Error("createEdgeLabelBackgroundProgram: shaderConfig must declare at least one path");var o=me(),l=Z([].concat(M(i),[o])),_=ze([].concat(M(i),[o]),l),b=va(r),T=(function(S){function x(m,f,d){var u;return q(this,x),u=$(this,x,[m,f,d]),P(u,"totalCount",0),P(u,"bufferCapacity",0),P(u,"edgeAttributeTexture",null),u.edgeAttributeTexture=new Ie(m,l),u.packedAttributeData=new Float32Array(l.floatsPerItem),u}return K(x,S),X(x,[{key:"getDefinition",value:function(){for(var f=WebGL2RenderingContext,d=f.FLOAT,u=f.UNSIGNED_BYTE,c=f.TRIANGLE_STRIP,v=[],p=0;p<xt;p++)v.push([p]);var h=["u_matrix","u_sizeRatio","u_correctionRatio","u_pixelRatio","u_cameraAngle","u_resolution","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_edgeDataTexture","u_edgeDataTextureWidth","u_edgeFrameTexture","u_edgeFrameTextureWidth"];return s==="scaled"&&h.push("u_zoomSizeRatio"),l.floatsPerItem>0&&h.push("u_edgeAttributeTexture","u_edgeAttributeTextureWidth","u_edgeAttributeTexelsPerEdge"),{VERTICES:xt,VERTEX_SHADER_SOURCE:b,FRAGMENT_SHADER_SOURCE:ma,METHOD:c,UNIFORMS:h,ATTRIBUTES:[{name:"a_edgeIndex",size:1,type:d},{name:"a_edgeAttrIndex",size:1,type:d},{name:"a_baseFontSize",size:1,type:d},{name:"a_totalTextWidth",size:1,type:d},{name:"a_positionMode",size:1,type:d},{name:"a_margin",size:1,type:d},{name:"a_padding",size:1,type:d},{name:"a_color",size:4,type:u,normalized:!0},{name:"a_id",size:4,type:u,normalized:!0}],CONSTANT_ATTRIBUTES:[{name:"a_vertexIndex",size:1,type:d}],CONSTANT_DATA:v}}},{key:"processEdgeLabelBackground",value:function(f,d,u){var c=0;if(this.edgeAttributeTexture&&l.floatsPerItem>0){c=this.edgeAttributeTexture.allocate(d);var v=this.packedAttributeData;Fe(_,u.edgeAttributes,v,"",ga,0),this.edgeAttributeTexture.updateAllAttributes(d,v)}var p=this.floats,h=this.ints,g=f*this.STRIDE;p[g++]=u.edgeIndex,p[g++]=c,p[g++]=u.baseFontSize,p[g++]=u.totalTextWidth,p[g++]=u.positionMode,p[g++]=u.margin,p[g++]=u.padding,p[g++]=u.color,h[g++]=u.id}},{key:"setUniforms",value:function(f,d){var u=d.gl,c=d.uniformLocations;if(u.uniformMatrix3fv(c.u_matrix,!1,f.matrix),u.uniform1f(c.u_sizeRatio,f.sizeRatio),u.uniform1f(c.u_correctionRatio,f.correctionRatio),u.uniform1f(c.u_pixelRatio,f.pixelRatio),u.uniform1f(c.u_cameraAngle,f.cameraAngle),u.uniform2f(c.u_resolution,f.width,f.height),c.u_nodeDataTexture!==void 0&&u.uniform1i(c.u_nodeDataTexture,f.nodeDataTextureUnit),c.u_nodeDataTextureWidth!==void 0&&u.uniform1i(c.u_nodeDataTextureWidth,f.nodeDataTextureWidth),c.u_minNodeSize!==void 0&&u.uniform1f(c.u_minNodeSize,f.minNodeSize*f.sizeRatio),c.u_edgeDataTexture!==void 0&&u.uniform1i(c.u_edgeDataTexture,f.edgeDataTextureUnit),c.u_edgeDataTextureWidth!==void 0&&u.uniform1i(c.u_edgeDataTextureWidth,f.edgeDataTextureWidth),c.u_edgeFrameTexture!==void 0&&u.uniform1i(c.u_edgeFrameTexture,f.edgeFrameTextureUnit),c.u_edgeFrameTextureWidth!==void 0&&u.uniform1i(c.u_edgeFrameTextureWidth,f.edgeFrameTextureWidth),s==="scaled"&&c.u_zoomSizeRatio!==void 0){var v=this.renderer.getSetting("zoomToSizeRatioFunction");u.uniform1f(c.u_zoomSizeRatio,1/v(f.zoomRatio))}this.edgeAttributeTexture&&l.floatsPerItem>0&&c.u_edgeAttributeTexture!==void 0&&(this.edgeAttributeTexture.bind(ie),u.uniform1i(c.u_edgeAttributeTexture,ie),u.uniform1i(c.u_edgeAttributeTextureWidth,this.edgeAttributeTexture.getTextureWidth()),u.uniform1i(c.u_edgeAttributeTexelsPerEdge,this.edgeAttributeTexture.getTexelsPerItem()))}},{key:"renderProgram",value:function(f,d){this.edgeAttributeTexture&&l.floatsPerItem>0&&this.edgeAttributeTexture.upload(),V(x,"renderProgram",this,3)([f,d])}},{key:"kill",value:function(){this.edgeAttributeTexture&&(this.edgeAttributeTexture.kill(),this.edgeAttributeTexture=null),V(x,"kill",this,3)([])}},{key:"drawWebGL",value:function(f,d){var u=d.gl;this.totalCount!==0&&u.drawArraysInstanced(u.TRIANGLE_STRIP,0,this.VERTICES,this.totalCount)}},{key:"reallocate",value:function(f){this.totalCount=f,f>this.bufferCapacity&&(this.bufferCapacity=Math.max(f,Math.ceil(this.bufferCapacity*1.5)||10),V(x,"reallocate",this,3)([this.bufferCapacity]))}}])})(ue);return new T(e,n,t)}function Ut(e){var n,t,a,r,i,s;return{paths:e.paths,headLengthRatio:(n=e.headLengthRatio)!==null&&n!==void 0?n:0,tailLengthRatio:(t=e.tailLengthRatio)!==null&&t!==void 0?t:0,fontSizeMode:(a=e.fontSizeMode)!==null&&a!==void 0?a:"fixed",minVisibilityThreshold:(r=e.minVisibilityThreshold)!==null&&r!==void 0?r:.7,fullVisibilityThreshold:(i=e.fullVisibilityThreshold)!==null&&i!==void 0?i:.8,keepUpright:(s=e.keepUpright)!==null&&s!==void 0?s:!0}}var _a=J.fontSize,xa=17/64;function ba(e){var n=e.paths,t=e.hasBorder,a=t===void 0?!1:t,r=e.fontSizeMode,i=r===void 0?"fixed":r,s=e.minVisibilityThreshold,o=s===void 0?.5:s,l=e.fullVisibilityThreshold,_=l===void 0?.6:l,b=e.keepUpright,T=b===void 0?!0:b,S=i==="scaled",x=n.some(function(c){return c.hasSharpCorners}),m=me(),f=Z([].concat(M(n),[m])),d=Se(f),u=`#version 300 es

// ============================================================================
// Attributes - Per Character (Instanced)
// ============================================================================

// Edge geometry: indices for texture lookup
// Edge data (source/target node indices, thickness, head/tail ratios) is fetched from edge data texture
// Edge path attributes (curvature, etc.) are fetched from edge attribute texture
in float a_edgeIndex;       // Index into edge data texture
in float a_edgeAttrIndex;   // Index into edge attribute texture (for curvature, etc.)
in float a_baseFontSize;    // Base font size in pixels (per-label)

// Character metrics (in glyph units = atlas font size pixels)
in vec4 a_charMetrics;      // (charTextOffset, charAdvance, totalTextWidth, positionMode)
in vec4 a_charDims;         // (charSize.x, charSize.y, charOffset.x, charOffset.y)

// Atlas texture coordinates
in vec4 a_texCoords;        // (x, y, width, height) in atlas pixels

// Label parameters
in vec2 a_labelParams;      // (margin, atlas layer)

// Appearance
in vec4 a_color;            // Character color (RGBA, normalized)
`.concat(a?"in vec4 a_borderColor;      // Border color (RGBA, normalized)":"",`

// ============================================================================
// Attributes - Per Vertex (Constant)
// ============================================================================

in vec2 a_quadCorner;       // Quad corner: (0,0), (1,0), (0,1), (1,1)

// ============================================================================
// Uniforms
// ============================================================================

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;
uniform float u_pixelRatio;
uniform float u_cameraAngle;    // Required by node shape SDFs
// u_sdfBufferPixels kept for ABI compatibility but unused in shader
uniform float u_sdfBufferPixels;
uniform vec2 u_resolution;
uniform vec2 u_atlasSize;
uniform sampler2D u_nodeDataTexture; // Shared texture with node position/size/shape data
uniform int u_nodeDataTextureWidth;  // Width of 2D node data texture for coordinate calculation
uniform sampler2D u_edgeDataTexture; // Shared texture with edge data
uniform int u_edgeDataTextureWidth;  // Width of 2D edge data texture for coordinate calculation
uniform sampler2D u_edgeFrameTexture; // Per-edge clamp (tStart, tEnd, straightenFactor, pathLength)
uniform int u_edgeFrameTextureWidth;
`).concat(S?"uniform float u_zoomSizeRatio;  // Zoom-based size ratio from zoomToSizeRatioFunction":"",`

// Edge path attribute texture uniforms (for curvature and other path attributes)
`).concat(d.uniformDeclarations,`

// ============================================================================
// Varyings
// ============================================================================

out vec3 v_texCoord;
out vec4 v_color;
`).concat(a?"out vec4 v_borderColor;":"",`
out float v_edgeFade;  // 0 = fully visible, 1 = fully faded (outside body)
out float v_alphaModifier;  // 0-1 based on label visibility ratio
out float v_fontScale;  // Ratio of rendered font size to atlas font size
`).concat(a?"out float v_positionMode;  // Position mode for conditional border (0=over needs border)":"",`

// ============================================================================
// Constants
// ============================================================================

const float bias = 255.0 / 254.0;
const float FADE_WIDTH_PIXELS = 15.0;  // Width of fade gradient in pixels
const float ATLAS_FONT_SIZE = `).concat(H(_a),`;  // Base font size used in SDF atlas
const float VERTICAL_CENTER_RATIO = `).concat(H(xa),`;  // Baseline to visual center ratio

// ============================================================================
// Path Attribute Variables (set in main, used by path functions)
// ============================================================================
// Path attributes are fetched from the edge attribute texture and stored in
// variables with v_ prefix (e.g., v_curvature) for path functions to access.
`).concat(d.vertexVaryingDeclarations.replace(/out /g,""),`

// Node size variables (set in main, used by some path functions like loops).
// These mirror the v_sourceNodeSize / v_targetNodeSize varyings in generator.ts,
// but are plain floats here since the label shader is vertex-only.
float v_sourceNodeSize;
float v_targetNodeSize;

// Shared preamble: shape SDFs, path functions + selectors, clamp, helpers.
`).concat(Gt({paths:n,minVisibilityThreshold:o,fullVisibilityThreshold:_}),`

// ============================================================================
// Main
// ============================================================================

void main() {
  // -------------------------------------------------------------------------
  // Fetch edge data from edge texture (2 texels per edge)
  // -------------------------------------------------------------------------
  // Texel 0: sourceNodeIndex, targetNodeIndex, thickness, reserved
  // Texel 1: headLengthRatio, tailLengthRatio, pathId, extremityIds
  int edgeIdx = int(a_edgeIndex);
  int texel0Idx = edgeIdx * 2;
  int texel1Idx = edgeIdx * 2 + 1;
  ivec2 edgeTexCoord0 = ivec2(texel0Idx % u_edgeDataTextureWidth, texel0Idx / u_edgeDataTextureWidth);
  ivec2 edgeTexCoord1 = ivec2(texel1Idx % u_edgeDataTextureWidth, texel1Idx / u_edgeDataTextureWidth);
  vec4 edgeData0 = texelFetch(u_edgeDataTexture, edgeTexCoord0, 0);
  vec4 edgeData1 = texelFetch(u_edgeDataTexture, edgeTexCoord1, 0);

  // Unpack edge data
  int srcIdx = int(edgeData0.x);
  int tgtIdx = int(edgeData0.y);
  float thickness = edgeData0.z;
  // edgeData0.w is reserved
  float headLengthRatio = edgeData1.x;
  float tailLengthRatio = edgeData1.y;
  int pathId = int(edgeData1.z);  // Path type for multi-path support
  float baseFontSize = a_baseFontSize;

  // -------------------------------------------------------------------------
  // Fetch path attributes from edge attribute texture
  // -------------------------------------------------------------------------
  // Note: The fetch code uses 'edgeIdx' variable, so we set it to the attribute texture index
  {
    int edgeIdx = int(a_edgeAttrIndex);  // Use attribute texture index for path attributes
`).concat(d.fetchCode,`
`).concat(d.varyingAssignments,`
  }

  // -------------------------------------------------------------------------
  // Fetch node data from node texture (geometry texel + rotation-flags texel)
  // -------------------------------------------------------------------------
  vec4 srcNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, srcIdx);
  vec4 tgtNodeData = readNodeData(u_nodeDataTexture, u_nodeDataTextureWidth, tgtIdx);

  vec2 source = srcNodeData.xy;
  vec2 target = tgtNodeData.xy;
  float sourceSize = srcNodeData.z;
  float targetSize = tgtNodeData.z;
  v_sourceNodeSize = sourceSize;
  v_targetNodeSize = targetSize;
  float charTextOffset = a_charMetrics.x;
  float charAdvance = a_charMetrics.y;
  float totalTextWidth = a_charMetrics.z;
  float positionMode = a_charMetrics.w;
  vec2 charSize = a_charDims.xy;
  vec2 charOffset = a_charDims.zw;
  float margin = a_labelParams.x;

  // -------------------------------------------------------------------------
  // Compute pixel-to-graph and label-size-to-graph conversions
  // -------------------------------------------------------------------------
  // This converts screen pixels to graph units such that N pixels on screen
  // becomes N pixels regardless of zoom level.
  // matrixScaleX is how much the matrix scales graph units to clip space
  float matrixScaleX = length(vec2(u_matrix[0][0], u_matrix[1][0]));
  float pixelToGraph = 2.0 / (matrixScaleX * u_resolution.x);
  // Label sizes are in pixels, and scaled ones follow the zoom.
  float zoomScale = `).concat(S?"u_zoomSizeRatio":"1.0",`;
  float sizeToGraph = pixelToGraph * zoomScale;

  // -------------------------------------------------------------------------
  // Step 1: Convert thickness to WebGL units
  // -------------------------------------------------------------------------
  float webGLThickness = thickness * u_correctionRatio / u_sizeRatio;

  // -------------------------------------------------------------------------
  // Step 2: Compute body bounds (truncated at node boundaries + extremities)
  // -------------------------------------------------------------------------
  vec4 edgeClamp = readFrameTexel(u_edgeFrameTexture, u_edgeFrameTextureWidth, edgeIdx);
  vec3 bodyBounds = computeEdgeLabelBodyBounds(
    edgeClamp.x, edgeClamp.y, edgeClamp.w,
    webGLThickness, headLengthRatio, tailLengthRatio
  );
  float bodyStartDist = bodyBounds.x;
  float bodyEndDist = bodyBounds.y;
  float bodyLength = bodyBounds.z;

  // -------------------------------------------------------------------------
  // Step 3: Compute font scale and text dimensions
  // -------------------------------------------------------------------------
  // fontScale is in screen pixels per atlas pixel
  float fontScale = baseFontSize / ATLAS_FONT_SIZE * zoomScale;
  float textWidthWebGL = totalTextWidth * fontScale * pixelToGraph;
  float charOffsetWebGL = charTextOffset * fontScale * pixelToGraph;
  float charAdvanceWebGL = charAdvance * fontScale * pixelToGraph;

  // Font scale varying for fragment shader gamma scaling.
  // Ratio of rendered font size to atlas font size \u2014 used to tighten the
  // anti-aliasing band for large labels so they stay sharp.
  v_fontScale = fontScale;

  // -------------------------------------------------------------------------
  // Step 4: Alpha modifier from how much of the label fits in the body
  // -------------------------------------------------------------------------
  float alphaModifier = computeEdgeLabelAlpha(bodyLength, textWidthWebGL);

  // -------------------------------------------------------------------------
  // Step 5: Compute character center offset (truncation check moved to after curvature adjustment)
  // -------------------------------------------------------------------------
  // Body center in arc distance
  float bodyCenterDist = (bodyStartDist + bodyEndDist) * 0.5;

  float centerT = queryPathTAtDistance(pathId, bodyCenterDist, source, target);
  float screenDir = computeEdgeLabelScreenDir(pathId, centerT, source, target, u_matrix);

  // Reversed labels lay their characters out from target to source
  float readingSign = `).concat(T?"screenDir":"1.0",`;

  // Character center position relative to label center (on centerline, before curvature adjustment)
  float charCenterOffset = readingSign * (charOffsetWebGL + charAdvanceWebGL * 0.5 - textWidthWebGL * 0.5);

  // -------------------------------------------------------------------------
  // Step 6: Compute perpendicular offset based on position mode
  // -------------------------------------------------------------------------
  // Position modes: 0=over, 1=above, 2=below, 3=auto
  // Needed early for curvature-adaptive character spacing in Step 7
  float halfThickness = webGLThickness * 0.5;
  float marginWebGL = margin * sizeToGraph;
  float halfTextHeight = baseFontSize * 0.35 * sizeToGraph;
  float perpOffset = computeEdgeLabelPerpOffset(
    positionMode, halfThickness, marginWebGL, halfTextHeight, readingSign, screenDir
  );

  // -------------------------------------------------------------------------
  // Step 7: Position character on path using offset path traversal
  // -------------------------------------------------------------------------
  // For "over" mode (perpOffset = 0), use simple centerline placement
  // For above/below modes, walk along the offset path to find correct position
  float charT;

  if (perpOffset == 0.0) {
    // Simple case: place on centerline
    float charArcDist = bodyCenterDist + charCenterOffset;
    charT = queryPathTAtDistance(pathId, charArcDist, source, target);
  } else {
    // Offset path traversal: walk along the offset curve to find character position
    // This ensures even character spacing regardless of curvature

    `).concat(x?`// -----------------------------------------------------------------------
    // Corner skip setup for step/taxi edges with above/below labels
    // -----------------------------------------------------------------------
    // At concave corners (inner side of the bend), characters would bunch up
    // because the offset path has near-zero arc length. We detect corner
    // crossings during the offset path traversal and add skip distance.

    // Get corner t values and concavity
    vec2 cornerTs = queryGetCornerTs(pathId, source, target);
    vec2 concavity = queryGetCornerConcavity(pathId, source, target, perpOffset);

    // Skip distance in graph units, proportional to on-screen font size
    float skipDistGraph = STEP_INNER_CORNER_SKIP_FACTOR * baseFontSize * sizeToGraph;

    // Corner t values for detecting crossings during traversal
    float corner1T = cornerTs.x;
    float corner2T = cornerTs.y;
    bool corner1IsConcave = concavity.x > 0.5;
    bool corner2IsConcave = concavity.y > 0.5;`:"",`

    // Target distance along offset path from center
    float targetOffsetDist = abs(charCenterOffset);

    // Handle center character (charCenterOffset \u2248 0) - no search needed
    if (targetOffsetDist < 0.0001) {
      charT = centerT;
    } else {
      vec2 centerPos = queryPathPosition(pathId, centerT, source, target);
      vec2 centerNormal = queryPathNormal(pathId, centerT, source, target);
      vec2 offsetCenter = centerPos + centerNormal * perpOffset;

      float searchDir = charCenterOffset > 0.0 ? 1.0 : -1.0;

      // Search bounds (t values for body start and end)
      float tBodyStart = queryPathTAtDistance(pathId, bodyStartDist, source, target);
      float tBodyEnd = queryPathTAtDistance(pathId, bodyEndDist, source, target);

      // Walk along offset path to find character position
      float accumDist = 0.0;
      vec2 prevOffsetPos = offsetCenter;
      float prevT = centerT;
      float foundT = centerT;

      // Search range depends on direction
      float tSearchEnd = searchDir > 0.0 ? tBodyEnd : tBodyStart;

      `).concat(x?`// Track which concave corners we've crossed to add skip distance
      bool crossedCorner1 = false;
      bool crossedCorner2 = false;
      float effectiveTargetDist = targetOffsetDist;`:"",`

      const int STEPS = 32;
      for (int i = 1; i <= STEPS; i++) {
        // Step along centerline t, from center toward target
        float stepT = centerT + searchDir * float(i) * abs(tSearchEnd - centerT) / float(STEPS);

        `).concat(x?`// Check for concave corner crossings and add skip distance
        // Corner 1 crossing check
        if (corner1IsConcave && !crossedCorner1) {
          bool crossingCorner1 = (searchDir > 0.0)
            ? (prevT < corner1T && stepT >= corner1T)
            : (prevT > corner1T && stepT <= corner1T);
          if (crossingCorner1) {
            crossedCorner1 = true;
            effectiveTargetDist += skipDistGraph;
          }
        }

        // Corner 2 crossing check
        if (corner2IsConcave && !crossedCorner2) {
          bool crossingCorner2 = (searchDir > 0.0)
            ? (prevT < corner2T && stepT >= corner2T)
            : (prevT > corner2T && stepT <= corner2T);
          if (crossingCorner2) {
            crossedCorner2 = true;
            effectiveTargetDist += skipDistGraph;
          }
        }`:"",`

        // Compute offset position at this t
        vec2 stepPos = queryPathPosition(pathId, stepT, source, target);
        vec2 stepNormal = queryPathNormal(pathId, stepT, source, target);
        vec2 offsetPos = stepPos + stepNormal * perpOffset;

        // Distance along offset path
        float segDist = length(offsetPos - prevOffsetPos);

        `).concat(x?`if (accumDist + segDist >= effectiveTargetDist) {
          // Interpolate within segment to find exact t
          float remaining = effectiveTargetDist - accumDist;
          float segT = remaining / max(segDist, 0.0001);
          foundT = mix(prevT, stepT, segT);
          break;
        }`:`if (accumDist + segDist >= targetOffsetDist) {
          // Interpolate within segment to find exact t
          float remaining = targetOffsetDist - accumDist;
          float segT = remaining / max(segDist, 0.0001);
          foundT = mix(prevT, stepT, segT);
          break;
        }`,`

        accumDist += segDist;
        prevOffsetPos = offsetPos;
        prevT = stepT;
        // Update foundT to last valid position in case loop exhausts without finding target
        foundT = stepT;
      }

      charT = foundT;
    }
  }

  // Get position and tangent at final character position
  vec2 pathPos = queryPathPosition(pathId, charT, source, target);
  vec2 tangent = queryPathTangent(pathId, charT, source, target);

  // Compute perpendicular direction (90 degrees from tangent)
  vec2 perpDir = vec2(-tangent.y, tangent.x);

  // Apply perpendicular offset to path position
  vec2 offsetPathPos = pathPos + perpDir * perpOffset;

  // -------------------------------------------------------------------------
  // Step 8: Build character quad
  // -------------------------------------------------------------------------
  // Character size in screen pixels
  vec2 charSizePixels = charSize * fontScale;

  // Character offset from origin to the atlas region's top-left corner.
  // bearingX/bearingY already include the SDF buffer.
  vec2 charOffsetPixels = charOffset * fontScale;

  // The character's local X offset from pathPos (which is at character center)
  float charLocalX = -charAdvance * 0.5 * fontScale;

  // Build quad position:
  // - Start at character origin (charLocalX on X axis, 0 on Y axis = baseline)
  // - Add bearing offset to get to atlas region corner
  // - Add quad corner * size to get vertex position
  vec2 quadPos;
  quadPos.x = charLocalX + charOffsetPixels.x + a_quadCorner.x * charSizePixels.x;
  // charOffset.y = -bearingY (negated), so -charOffsetPixels.y = bearingY * fontScale
  // (distance from baseline to atlas region top, positive = upward)
  // Quad corner (0,0) = bottom-left, (1,1) = top-right
  quadPos.y = -charOffsetPixels.y - charSizePixels.y * (1.0 - a_quadCorner.y);

  // Center vertically on the path by offsetting by half the visual text height
  // VERTICAL_CENTER_RATIO is the distance from baseline to visual center as a ratio of atlas font size
  float verticalCenterOffset = VERTICAL_CENTER_RATIO * ATLAS_FONT_SIZE * fontScale;
  quadPos.y -= verticalCenterOffset;

  // -------------------------------------------------------------------------
  // Step 9: Rotate quad to align with tangent
  // -------------------------------------------------------------------------
  // Rotation matrix from the reading direction
  // readingDir = (cos(angle), sin(angle)), so we can build rotation directly
  vec2 readingDir = tangent * readingSign;
  mat2 rotation = mat2(readingDir.x, readingDir.y, -readingDir.y, readingDir.x);

  // Convert pixel offset to WebGL units for rotation
  vec2 quadPosWebGL = quadPos * pixelToGraph;

  // Rotate around character center on path
  vec2 rotatedOffset = rotation * quadPosWebGL;

  // Final position in graph space (using offset path position for above/below modes)
  vec2 worldPos = offsetPathPos + rotatedOffset;

  // -------------------------------------------------------------------------
  // Step 10: Transform to clip space
  // -------------------------------------------------------------------------
  vec3 clipPos = u_matrix * vec3(worldPos, 1.0);
  gl_Position = vec4(clipPos.xy, 0.0, 1.0);

  // -------------------------------------------------------------------------
  // Step 11: Texture coordinates
  // -------------------------------------------------------------------------
  // Flip Y for texture coordinates (texture Y goes down, quad Y goes up)
  vec2 texCorner = vec2(a_quadCorner.x, 1.0 - a_quadCorner.y);
  v_texCoord = vec3((a_texCoords.xy + texCorner * a_texCoords.zw) / u_atlasSize, a_labelParams.y);

  // -------------------------------------------------------------------------
  // Step 12: Pass color, border color, and alpha modifier
  // -------------------------------------------------------------------------
  v_color = a_color;
  v_color.a *= bias;
`).concat(a?`  v_borderColor = a_borderColor;
  v_borderColor.a *= bias;
  v_positionMode = positionMode;`:"",`
  v_alphaModifier = alphaModifier;

  // -------------------------------------------------------------------------
  // Step 13: Compute edge fade for soft truncation
  // -------------------------------------------------------------------------
  // Convert fade width from pixels to WebGL units
  float fadeWidthWebGL = FADE_WIDTH_PIXELS * pixelToGraph;

  // Compute the arc position of THIS VERTEX (not just character center)
  // The quad extends from charCenter - advance/2 to charCenter + advance/2
  // a_quadCorner.x is 0 for left edge, 1 for right edge
  float vertexLocalOffset = readingSign * (a_quadCorner.x - 0.5) * charAdvanceWebGL;
  float vertexArcOffset = charCenterOffset + vertexLocalOffset;

  // Compute distance from body edges (positive = inside body, negative = outside)
  float halfBody = bodyLength * 0.5;
  float distFromStart = vertexArcOffset + halfBody;  // Distance from body start edge
  float distFromEnd = halfBody - vertexArcOffset;    // Distance from body end edge
  float distFromEdge = min(distFromStart, distFromEnd);

  // Compute fade: 0 = fully visible (deep inside body), 1 = fully faded (at body edge)
  // Fade goes from 0 (at 2*fadeWidth inside) to 1 (at body edge)
  // This ensures text is fully transparent before reaching extremities
  v_edgeFade = 1.0 - smoothstep(0.0, fadeWidthWebGL * 2.0, distFromEdge);
}
`);return u}function Ta(){var e=arguments.length>0&&arguments[0]!==void 0?arguments[0]:{},n=e.hasBorder,t=n===void 0?!1:n,a=`#version 300 es
precision highp float;

in vec3 v_texCoord;
in vec4 v_color;
`.concat(t?"in vec4 v_borderColor;":"",`
in float v_edgeFade;  // 0 = fully visible, 1 = fully faded
in float v_alphaModifier;  // 0-1 based on label visibility ratio
in float v_fontScale;  // Ratio of rendered font size to atlas font size
`).concat(t?"in float v_positionMode;  // Position mode (0=over, 1=above, 2=below, 3=auto)":"",`

uniform mediump sampler2DArray u_atlas;
uniform float u_gamma;
uniform float u_sdfBuffer;
uniform float u_pixelRatio;
`).concat(t?"uniform float u_borderWidth;  // Border width in SDF units (normalized)":"",`

// Fragment output (single target - picking handled via separate pass)
out vec4 fragColor;

void main() {
  #ifdef PICKING_MODE
    // Edge labels are not pickable - discard all fragments in picking mode
    fragColor = vec4(0.0);
    discard;
  #else
  // SDF stores normalized distance: 0.5 = on edge, >0.5 = inside glyph
  float sdfValue = texture(u_atlas, v_texCoord).a;

  // Edge threshold accounting for SDF buffer padding
  float edge = 1.0 - u_sdfBuffer;

  // Scale gamma inversely with font scale so small labels get a wider AA band
  // (smoother) and large labels get a tighter band (sharper).
  float aaWidth = u_gamma / (u_pixelRatio * v_fontScale);

  // Apply edge fade for soft truncation at body boundaries
  // Also apply visibility-based alpha modifier for short edge labels
  float edgeAlpha = (1.0 - v_edgeFade) * v_alphaModifier;

`).concat(t?`  // Fill alpha: fully opaque inside the glyph
  float fillAlpha = smoothstep(edge - aaWidth, edge + aaWidth, sdfValue);

  // Only apply border for "over" position mode (v_positionMode == 0.0)
  // Labels positioned above/below/auto don't overlap the edge line and don't need borders
  if (v_positionMode < 0.5) {
    // Border rendering: compute alpha for both fill and border regions
    // Border extends from (edge - borderWidth) to edge
    float borderEdge = edge - u_borderWidth;

    // Border alpha: opaque in the border region (between borderEdge and edge)
    float borderAlpha = smoothstep(borderEdge - aaWidth, borderEdge + aaWidth, sdfValue);

    // Composite: fill on top of border
    // Border is visible where borderAlpha > 0 but fillAlpha < 1
    vec3 borderColorPremult = v_borderColor.rgb * v_borderColor.a * borderAlpha * edgeAlpha;
    vec3 fillColorPremult = v_color.rgb * v_color.a * fillAlpha * edgeAlpha;

    // Blend fill over border (fill replaces border where fill is opaque)
    float finalBorderAlpha = borderAlpha * (1.0 - fillAlpha);
    vec3 finalColor = fillColorPremult + v_borderColor.rgb * v_borderColor.a * finalBorderAlpha * edgeAlpha;
    float finalAlpha = (v_color.a * fillAlpha + v_borderColor.a * finalBorderAlpha) * edgeAlpha;

    fragColor = vec4(finalColor, finalAlpha);
  } else {
    // No border for above/below/auto positions - simple text rendering
    float finalAlpha = v_color.a * fillAlpha * edgeAlpha;
    fragColor = vec4(v_color.rgb * finalAlpha, finalAlpha);
  }`:`  // Smooth transition from transparent to opaque at glyph edge
  float alpha = smoothstep(edge - aaWidth, edge + aaWidth, sdfValue);

  // Premultiplied alpha output
  float finalAlpha = v_color.a * alpha * edgeAlpha;
  fragColor = vec4(v_color.rgb * finalAlpha, finalAlpha);`,`
  #endif
}
`);return a}function ya(e){var n=arguments.length>1&&arguments[1]!==void 0?arguments[1]:!1,t=arguments.length>2&&arguments[2]!==void 0?arguments[2]:"fixed",a=["u_matrix","u_sizeRatio","u_correctionRatio","u_pixelRatio","u_cameraAngle","u_sdfBufferPixels","u_resolution","u_atlasSize","u_atlas","u_gamma","u_sdfBuffer","u_nodeDataTexture","u_nodeDataTextureWidth","u_minNodeSize","u_edgeDataTexture","u_edgeDataTextureWidth","u_edgeFrameTexture","u_edgeFrameTextureWidth","u_edgeAttributeTexture","u_edgeAttributeTextureWidth","u_edgeAttributeTexelsPerEdge"];t==="scaled"&&a.push("u_zoomSizeRatio"),n&&a.push("u_borderWidth");var r=O(e),i;try{for(r.s();!(i=r.n()).done;){var s=i.value,o=O(s.uniforms),l;try{for(o.s();!(l=o.n()).done;){var _=l.value;a.includes(_.name)||a.push(_.name)}}catch(b){o.e(b)}finally{o.f()}}}catch(b){r.e(b)}finally{r.f()}return a}function Sa(e){var n=e.hasBorder,t=n===void 0?!1:n,a=e.fontSizeMode,r=a===void 0?"fixed":a;return{vertexShader:ba(e),fragmentShader:Ta({hasBorder:t}),uniforms:ya(e.paths,t,r)}}var Ra=new Map;function Aa(e){switch(e){case"over":return 0;case"above":return 1;case"below":return 2;case"auto":return 3;default:return 0}}function Ea(e,n,t,a){var r=a.color,i=a.margin,s=a.textBorder,o=Ut(a),l=o.paths,_=o.fontSizeMode,b=o.minVisibilityThreshold,T=o.fullVisibilityThreshold,S=o.keepUpright,x=!!s,m=Sa({paths:l,hasBorder:x,fontSizeMode:_,minVisibilityThreshold:b,fullVisibilityThreshold:T,keepUpright:S}),f=(function(d){function u(c,v,p){var h;q(this,u),h=$(this,u,[c,v,p]),P(h,"atlasTexture",null),P(h,"atlasNeedsUpdate",!1),P(h,"refreshTimeout",null),P(h,"labelGlyphCache",new Map),P(h,"edgeAttributeTexture",null);var g=me();if(h.attributeLayout=Z([].concat(M(l),[g])),h.attrDescriptors=ze([].concat(M(l),[g]),h.attributeLayout),h.edgeAttributeTexture=new Ie(c,h.attributeLayout),h.packedAttributeData=new Float32Array(h.attributeLayout.floatsPerItem),h.atlasManager=new Te,h.gamma=.025,h.sdfBuffer=J.cutoff,h.atlasTexture=zt(c),!h.atlasTexture)throw new Error("EdgeLabelProgram: failed to create atlas texture");h.atlasManager.on(Te.ATLAS_UPDATED_EVENT,function(){h.atlasNeedsUpdate=!0,h.refreshTimeout!==null&&clearTimeout(h.refreshTimeout),h.refreshTimeout=setTimeout(function(){h.refreshTimeout=null,h.renderer.refresh()},0)});var E={family:"sans-serif",weight:"normal",style:"normal"};return h.defaultFontKey=h.atlasManager.registerFont(E),h}return K(u,d),X(u,[{key:"getDefinition",value:function(){var v=WebGL2RenderingContext,p=v.FLOAT,h=v.UNSIGNED_BYTE,g=v.TRIANGLE_STRIP,E=new Set,R=[],z=O(l),A;try{for(z.s();!(A=z.n()).done;){var I=A.value,y=O(I.attributes),N;try{for(y.s();!(N=y.n()).done;){var D=N.value,C=D.name.startsWith("a_")?D.name:"a_".concat(D.name);E.has(C)||(E.add(C),R.push({name:C,size:D.size,type:D.type}))}}catch(W){y.e(W)}finally{y.f()}}}catch(W){z.e(W)}finally{z.f()}return{VERTICES:4,VERTEX_SHADER_SOURCE:m.vertexShader,FRAGMENT_SHADER_SOURCE:m.fragmentShader,METHOD:g,UNIFORMS:m.uniforms,ATTRIBUTES:[{name:"a_edgeIndex",size:1,type:p},{name:"a_edgeAttrIndex",size:1,type:p},{name:"a_baseFontSize",size:1,type:p},{name:"a_charMetrics",size:4,type:p},{name:"a_charDims",size:4,type:p},{name:"a_texCoords",size:4,type:p},{name:"a_labelParams",size:2,type:p},{name:"a_color",size:4,type:h,normalized:!0}].concat(M(x?[{name:"a_borderColor",size:4,type:h,normalized:!0}]:[]),M(R.filter(function(W){return!["a_curvature","curvature"].includes(W.name)}))),CONSTANT_ATTRIBUTES:[{name:"a_quadCorner",size:2,type:p}],CONSTANT_DATA:[[0,0],[1,0],[0,1],[1,1]]}}},{key:"prepareLabelGlyphs",value:function(v,p){if(p.hidden||!p.text){this.labelGlyphCache.delete(v);return}var h=p.text,g=p.fontKey||this.defaultFontKey;this.atlasManager.ensureGlyphs(h,g);var E=[],R=[],z=0,A=O(h),I;try{for(A.s();!(I=A.n()).done;){var y=I.value,N=y.codePointAt(0);if(N===void 0){E.push(void 0),R.push(z);continue}var D=this.atlasManager.getGlyph(N,g);E.push(D),R.push(z),D&&(z+=D.advance)}}catch(C){A.e(C)}finally{A.f()}this.labelGlyphCache.set(v,{glyphs:E,xOffsets:R,totalWidth:z})}},{key:"processCharacter",value:function(v,p,h,g){var E,R,z,A=this.floats,I=this.STRIDE,y=v*I,N=this.labelGlyphCache.get(p.parentKey);if(!N||!N.glyphs[g]){for(var D=0;D<I;D++)A[y+D]=0;return}var C=N.glyphs[g],W=N.xOffsets[g],F=u.labelColor,w=F&&ve(F)==="object"&&"color"in F&&F.color?F.color:p.color,L=ge(w),k=y;A[k++]=p.edgeIndex,A[k++]=(E=(R=this.edgeAttributeTexture)===null||R===void 0?void 0:R.getIndex(p.parentKey))!==null&&E!==void 0?E:0,A[k++]=p.size,A[k++]=W,A[k++]=C.advance,A[k++]=N.totalWidth,A[k++]=Aa(p.position),A[k++]=C.atlasWidth,A[k++]=C.atlasHeight,A[k++]=C.bearingX,A[k++]=-C.bearingY,A[k++]=C.atlasX,A[k++]=C.atlasY,A[k++]=C.atlasWidth,A[k++]=C.atlasHeight;var B=(z=u.labelMargin)!==null&&z!==void 0?z:p.margin;if(A[k++]=B,A[k++]=C.atlasIndex,A[k++]=L,x&&s){var G;typeof s.color=="string"?G=s.color:G=s.color.color||"#ffffff",A[k++]=ge(G)}var j=new Set,U=O(l),Y;try{for(U.s();!(Y=U.n()).done;){var we=Y.value,oe=O(we.attributes),he;try{for(oe.s();!(he=oe.n()).done;){var Re=he.value,We=Re.name.startsWith("a_")?Re.name.slice(2):Re.name;if(We!=="curvature"&&!j.has(We)){j.add(We);for(var Je=0;Je<Re.size;Je++)A[k++]=0}}}catch(ke){oe.e(ke)}finally{oe.f()}}}catch(ke){U.e(ke)}finally{U.f()}}},{key:"processEdgeLabel",value:function(v,p,h){if(this.prepareLabelGlyphs(v,h),this.edgeAttributeTexture&&!h.hidden&&h.text){this.edgeAttributeTexture.allocate(v);var g=this.packedAttributeData;Fe(this.attrDescriptors,h.edgeAttributes,g,"",Ra,0),this.edgeAttributeTexture.updateAllAttributes(v,g)}return V(u,"processLabel",this,3)([v,p,h])}},{key:"updateAtlasTexture",value:function(){if(this.atlasNeedsUpdate){var v=this.atlasManager.getTextures();v.length===0||!this.atlasTexture||(Ft(this.normalProgram.gl,this.atlasTexture,v),this.atlasNeedsUpdate=!1)}}},{key:"setUniforms",value:function(v,p){var h=p.gl,g=p.uniformLocations,E=Ke(this.atlasManager.getTextures());if(h.uniformMatrix3fv(g.u_matrix,!1,v.matrix),h.uniform1f(g.u_sizeRatio,v.sizeRatio),h.uniform1f(g.u_correctionRatio,v.correctionRatio),h.uniform1f(g.u_pixelRatio,v.pixelRatio),h.uniform1f(g.u_cameraAngle,v.cameraAngle),h.uniform1f(g.u_sdfBufferPixels,J.buffer),h.uniform2f(g.u_resolution,v.width,v.height),h.uniform2f(g.u_atlasSize,E[0],E[1]),h.uniform1f(g.u_gamma,this.gamma),h.uniform1f(g.u_sdfBuffer,this.sdfBuffer),h.activeTexture(h.TEXTURE0),h.bindTexture(h.TEXTURE_2D_ARRAY,this.atlasTexture),h.uniform1i(g.u_atlas,0),g.u_nodeDataTexture!==void 0&&h.uniform1i(g.u_nodeDataTexture,v.nodeDataTextureUnit),g.u_nodeDataTextureWidth!==void 0&&h.uniform1i(g.u_nodeDataTextureWidth,v.nodeDataTextureWidth),g.u_minNodeSize!==void 0&&h.uniform1f(g.u_minNodeSize,v.minNodeSize*v.sizeRatio),g.u_edgeDataTexture!==void 0&&h.uniform1i(g.u_edgeDataTexture,v.edgeDataTextureUnit),g.u_edgeDataTextureWidth!==void 0&&h.uniform1i(g.u_edgeDataTextureWidth,v.edgeDataTextureWidth),g.u_edgeFrameTexture!==void 0&&h.uniform1i(g.u_edgeFrameTexture,v.edgeFrameTextureUnit),g.u_edgeFrameTextureWidth!==void 0&&h.uniform1i(g.u_edgeFrameTextureWidth,v.edgeFrameTextureWidth),x&&s&&g.u_borderWidth!==void 0){var R=s.width/J.buffer*this.sdfBuffer;h.uniform1f(g.u_borderWidth,R)}if(this.edgeAttributeTexture&&g.u_edgeAttributeTexture!==void 0&&(this.edgeAttributeTexture.bind(ie),h.uniform1i(g.u_edgeAttributeTexture,ie),h.uniform1i(g.u_edgeAttributeTextureWidth,this.edgeAttributeTexture.getTextureWidth()),h.uniform1i(g.u_edgeAttributeTexelsPerEdge,this.edgeAttributeTexture.getTexelsPerItem())),_==="scaled"&&g.u_zoomSizeRatio!==void 0){var z=this.renderer.getSetting("zoomToSizeRatioFunction"),A=1/z(v.zoomRatio);h.uniform1f(g.u_zoomSizeRatio,A)}}},{key:"renderProgram",value:function(v,p){this.updateAtlasTexture(),this.atlasManager.hasPendingGlyphs()&&(this.atlasManager.flush(),this.updateAtlasTexture()),this.edgeAttributeTexture&&this.edgeAttributeTexture.upload(),V(u,"renderProgram",this,3)([v,p])}},{key:"registerFont",value:function(v){var p=arguments.length>1&&arguments[1]!==void 0?arguments[1]:"normal",h=arguments.length>2&&arguments[2]!==void 0?arguments[2]:"normal";return this.atlasManager.registerFont({family:v,weight:p,style:h})}},{key:"getAtlasManager",value:function(){return this.atlasManager}},{key:"ensureGlyphsReady",value:function(v,p){var h=p||this.defaultFontKey,g=O(v),E;try{for(g.s();!(E=g.n()).done;){var R=E.value;this.atlasManager.ensureGlyphs(R,h)}}catch(z){g.e(z)}finally{g.f()}this.atlasManager.flush()}},{key:"measureLabelAtlasWidth",value:function(v,p){var h=p||this.defaultFontKey;this.atlasManager.ensureGlyphs(v,h),this.atlasManager.hasPendingGlyphs()&&this.atlasManager.flush();var g=0,E=O(v),R;try{for(E.s();!(R=E.n()).done;){var z=R.value,A=z.codePointAt(0);if(A!==void 0){var I=this.atlasManager.getGlyph(A,h);I&&(g+=I.advance)}}}catch(y){E.e(y)}finally{E.f()}return g}},{key:"measureLabel",value:function(v,p,h){var g=this.measureLabelAtlasWidth(v,h),E=p/J.fontSize;return{width:g*E,height:p,textHeight:p}}},{key:"kill",value:function(){var v=this.normalProgram.gl;this.refreshTimeout!==null&&(clearTimeout(this.refreshTimeout),this.refreshTimeout=null),this.atlasTexture&&(v.deleteTexture(this.atlasTexture),this.atlasTexture=null),this.edgeAttributeTexture&&(this.edgeAttributeTexture.kill(),this.edgeAttributeTexture=null),this.atlasManager.destroy(),this.labelGlyphCache.clear(),V(u,"kill",this,3)([])}}])})(It);return P(f,"labelColor",r),P(f,"labelMargin",i),new f(e,n,t)}function Da(){var e=`
// No extremity - always returns positive (outside)
float extremity_none(vec2 uv, float lengthRatio, float widthRatio) {
  return 1.0;
}
`;return{name:"none",glsl:e,length:0,widthFactor:1,margin:0,uniforms:[],attributes:[]}}function Xa(e,n,t,a,r,i,s){var o,l,_=Mt(a),b=_.paths,T=_.layers,S=_.defaultHead,x=_.defaultTail,m=[Da()].concat(M(_.extremities)),f={},d={};b.forEach(function(y,N){return f[y.name]=N}),m.forEach(function(y,N){return d[y.name]=N});var u=(o=d[S])!==null&&o!==void 0?o:0,c=(l=d[x])!==null&&l!==void 0?l:0,v=null,p=Z([].concat(M(b),M(T))),h=(function(y){function N(D,C,W){var F;q(this,N),v||(v=_t({paths:b,extremities:m,layers:T,antialias:r})),F=$(this,N,[D,C,W]),P(F,"layerLifecycles",new Map),P(F,"needsShaderRegeneration",!1),P(F,"edgeAttributeTexture",null),P(F,"layout",p),P(F,"attrDescriptors",[]),P(F,"lifecycleIndexOffset",b.length),F._pickingBuffer=C,F.edgeAttributeTexture=new Ie(D,F.layout),F.packedAttributeData=new Float32Array(F.layout.floatsPerItem),T.forEach(function(L,k){if(L.lifecycle){var B={gl:D,renderer:{refresh:function(){return W.refresh()}},getUniformLocation:function(j){return D.getUniformLocation(F.normalProgram.program,j)},requestShaderRegeneration:function(){F.needsShaderRegeneration=!0},requestRefresh:function(){W.refresh()}};F.layerLifecycles.set(k,L.lifecycle(B))}}),F.layerLifecycles.forEach(function(L){var k;return(k=L.init)===null||k===void 0?void 0:k.call(L)});var w=new Map;return F.layerLifecycles.forEach(function(L,k){L.getAttributeData&&w.set(b.length+k,L)}),F.attrDescriptors=ze([].concat(M(b),M(T)),F.layout,w),F}return K(N,y),X(N,[{key:"getAttributeTexture",value:function(){return this.edgeAttributeTexture}},{key:"resolveEdgeIds",value:function(C,W,F){var w=C,L=0,k=u,B=c,G=W?w.selfLoopPath:F&&w.parallelPath?w.parallelPath:w.path;G&&f[G]!==void 0&&(L=f[G]),w.head&&w.head!=="none"&&d[w.head]!==void 0&&(k=d[w.head]),w.tail&&w.tail!=="none"&&d[w.tail]!==void 0&&(B=d[w.tail]);var j=m[k],U=m[B];return{pathId:L,headId:k,tailId:B,headLengthRatio:ee(j.length)?0:j.length,tailLengthRatio:ee(U.length)?0:U.length}}},{key:"getDefinition",value:function(){var C=WebGL2RenderingContext,W=C.TRIANGLE_STRIP,F=W,w=v;return{VERTICES:w.verticesPerEdge,VERTEX_SHADER_SOURCE:w.vertexShader,FRAGMENT_SHADER_SOURCE:w.fragmentShader,METHOD:F,UNIFORMS:w.uniforms,ATTRIBUTES:w.attributes,CONSTANT_ATTRIBUTES:w.constantAttributes,CONSTANT_DATA:w.constantData}}},{key:"maybeRegenerateShaders",value:function(){var C=this;if(this.needsShaderRegeneration){this.needsShaderRegeneration=!1;var W=T.map(function(j,U){var Y=C.layerLifecycles.get(U);return Y!=null&&Y.regenerate?Y.regenerate():j});v=_t({paths:b,extremities:m,layers:W,antialias:this.renderer.getSetting("antialiasEdges")});var F=this.normalProgram.gl,w=this.normalProgram,L=w.program,k=w.buffer,B=w.vertexShader,G=w.fragmentShader;F.deleteProgram(L),F.deleteBuffer(k),F.deleteShader(B),F.deleteShader(G),this.normalProgram=this.getProgramInfo("normal",F,v.vertexShader,v.fragmentShader,this._pickingBuffer)}}},{key:"process",value:function(C,W,F,w,L,k){var B=W*this.STRIDE;if(L.visibility==="hidden"||F.visibility==="hidden"||w.visibility==="hidden"){for(var G=B+this.STRIDE;B<G;B++)this.floats[B]=0;this.floats[W*this.STRIDE]=Pt;return}this.processVisibleItem(Me(C),B,F,w,L,k)}},{key:"processVisibleItem",value:function(C,W,F,w,L,k){var B,G=this.floats,j=this.ints;G[W++]=k,G[W++]=ge(L.color),j[W++]=C,G[W++]=(B=L.opacity)!==null&&B!==void 0?B:1;var U=this.packedAttributeData;Fe(this.attrDescriptors,L,U,L.color,this.layerLifecycles,this.lifecycleIndexOffset),this.edgeAttributeTexture.updateAllAttributesAtRow(k,U)}},{key:"setUniforms",value:function(C,W){var F=this,w=W.gl,L=W.uniformLocations;L.u_matrix&&w.uniformMatrix3fv(L.u_matrix,!1,C.matrix),L.u_sizeRatio&&w.uniform1f(L.u_sizeRatio,C.sizeRatio),L.u_correctionRatio&&w.uniform1f(L.u_correctionRatio,C.correctionRatio),L.u_zoomRatio&&w.uniform1f(L.u_zoomRatio,C.zoomRatio),L.u_pixelRatio&&w.uniform1f(L.u_pixelRatio,C.pixelRatio),L.u_cameraAngle&&w.uniform1f(L.u_cameraAngle,C.cameraAngle),L.u_feather&&w.uniform1f(L.u_feather,C.antiAliasingFeather),L.u_minEdgeThickness&&w.uniform1f(L.u_minEdgeThickness,C.minEdgeThickness),L.u_pickingPadding&&w.uniform1f(L.u_pickingPadding,C.edgePickingPadding),L.u_nodeDataTexture&&w.uniform1i(L.u_nodeDataTexture,C.nodeDataTextureUnit),L.u_nodeDataTextureWidth&&w.uniform1i(L.u_nodeDataTextureWidth,C.nodeDataTextureWidth),L.u_minNodeSize&&w.uniform1f(L.u_minNodeSize,C.minNodeSize*C.sizeRatio),L.u_edgeDataTexture&&w.uniform1i(L.u_edgeDataTexture,C.edgeDataTextureUnit),L.u_edgeDataTextureWidth&&w.uniform1i(L.u_edgeDataTextureWidth,C.edgeDataTextureWidth),L.u_edgeFrameTexture&&w.uniform1i(L.u_edgeFrameTexture,C.edgeFrameTextureUnit),L.u_edgeFrameTextureWidth&&w.uniform1i(L.u_edgeFrameTextureWidth,C.edgeFrameTextureWidth),this.edgeAttributeTexture&&this.layout.floatsPerItem>0&&(this.edgeAttributeTexture.bind(ie),L.u_edgeAttributeTexture&&w.uniform1i(L.u_edgeAttributeTexture,ie),L.u_edgeAttributeTextureWidth&&w.uniform1i(L.u_edgeAttributeTextureWidth,this.edgeAttributeTexture.getTextureWidth()),L.u_edgeAttributeTexelsPerEdge&&w.uniform1i(L.u_edgeAttributeTexelsPerEdge,this.edgeAttributeTexture.getTexelsPerItem()));var k=new Set;b.forEach(function(B){B.uniforms.forEach(function(G){k.has(G.name)||(k.add(G.name),F.setTypedUniform(G,W))})}),m.forEach(function(B){B.uniforms.forEach(function(G){k.has(G.name)||(k.add(G.name),F.setTypedUniform(G,W))})}),T.forEach(function(B){B.uniforms.forEach(function(G){k.has(G.name)||(k.add(G.name),F.setTypedUniform(G,W))})})}},{key:"render",value:function(C,W,F){this.maybeRegenerateShaders(),V(N,"render",this,3)([C,W,F])}},{key:"renderProgram",value:function(C,W){this.layerLifecycles.forEach(function(F){var w;return(w=F.beforeRender)===null||w===void 0?void 0:w.call(F)}),V(N,"renderProgram",this,3)([C,W])}},{key:"uploadAttributeTexture",value:function(){this.edgeAttributeTexture&&this.layout.floatsPerItem>0&&this.edgeAttributeTexture.upload()}},{key:"kill",value:function(){this.layerLifecycles.forEach(function(C){var W;return(W=C.kill)===null||W===void 0?void 0:W.call(C)}),this.edgeAttributeTexture&&(this.edgeAttributeTexture.kill(),this.edgeAttributeTexture=null),V(N,"kill",this,3)([])}}])})(ue),g=m[u],E=m[c],R=ae({paths:b,headLengthRatio:ee(g.length)?0:g.length,tailLengthRatio:ee(E.length)?0:E.length},a.label),z=Ut(R),A=function(){return{labelProgram:Ea(e,null,t,R),labelBackgroundProgram:pa(e,n,t,{shaderConfig:z})}},I=new sa(e,{paths:b,extremities:m,layers:T,nodeShapes:i,nodeLayers:s});return{edgeProgram:new h(e,null,t),createLabelPrograms:A,framePass:I}}export{P as a,ae as b,M as c,q as d,X as e,$ as f,K as g,ve as h,ee as i,Pa as j,La as k,$t as l,me as m,Ia as n,za as o,Ge as p,Ue as q,He as r,Ve as s,ct as t,H as u,St as v,Le as w,Qt as x,ka as y,Ma as z,Jt as A,Oa as B,Ga as C,en as D,tn as E,Xe as F,ye as G,nn as H,Ba as I,At as J,je as K,Ua as L,Et as M,an as N,Dt as O,rn as P,on as Q,ln as R,sn as S,Ct as T,Ye as U,ne as V,se as W,un as X,ce as Y,dn as Z,gn as _,ue as $,mn as aa,pn as ba,Ha as ca,Tn as da,yn as ea,Sn as fa,Rn as ga,ht as ha,An as ia,En as ja,Dn as ka,Cn as la,Pn as ma,It as na,Te as oa,Wn as pa,kn as qa,Mn as ra,On as sa,Gn as ta,Nt as ua,Va as va,wt as wa,qa as xa,_t as ya,sa as za,pa as Aa,Sa as Ba,Ea as Ca,Xa as Da};
