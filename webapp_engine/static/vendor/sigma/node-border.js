import"./chunk-4Q4RWLJ4.js";import"./chunk-UV2ECO7F.js";import"./chunk-O6Q4HPPW.js";import"./chunk-7R23AKWX.js";import"./chunk-FKSM5GZL.js";import{b as x,c as g,e as A,f as E,g as F}from"./chunk-LJPUYMKJ.js";import"./chunk-ANBFBFOE.js";import{j as C,u as y}from"./chunk-IQRNJUMI.js";import{r as h}from"./chunk-MQX2FDUY.js";import"./chunk-66G6UKY3.js";import"./chunk-SQE76S5B.js";function S(r,e){(e==null||e>r.length)&&(e=r.length);for(var n=0,i=Array(e);n<e;n++)i[n]=r[n];return i}function R(r){if(Array.isArray(r))return S(r)}function U(r){if(typeof Symbol<"u"&&r[Symbol.iterator]!=null||r["@@iterator"]!=null)return Array.from(r)}function I(r,e){if(r){if(typeof r=="string")return S(r,e);var n={}.toString.call(r).slice(8,-1);return n==="Object"&&r.constructor&&(n=r.constructor.name),n==="Map"||n==="Set"?Array.from(r):n==="Arguments"||/^(?:Ui|I)nt(?:8|16|32)(?:Clamped)?Array$/.test(n)?S(r,e):void 0}}function W(){throw new TypeError(`Invalid attempt to spread non-iterable instance.
In order to be iterable, non-array objects must have a [Symbol.iterator]() method.`)}function f(r){return R(r)||U(r)||I(r)||W()}function b(r){"@babel/helpers - typeof";return b=typeof Symbol=="function"&&typeof Symbol.iterator=="symbol"?function(e){return typeof e}:function(e){return e&&typeof Symbol=="function"&&e.constructor===Symbol&&e!==Symbol.prototype?"symbol":typeof e},b(r)}function z(r){return b(r)==="object"&&r!==null&&"attribute"in r}function T(r){return typeof r=="string"}function d(r){return b(r)==="object"&&r!==null&&"attribute"in r}function G(r){var e=r.filter(function(t){return t.fill}).length,n=y(e||1),i=r.flatMap(function(t,o){if(t.fill)return[];var c=t.size,B=t.mode,P=B==="pixels",s;return d(c)?s="v_borderSize_".concat(o+1):s=y(typeof c=="number"?c:0),P?["  float borderSize_".concat(o+1," = ").concat(s," * context.pixelToUV;")]:["  float borderSize_".concat(o+1," = context.shapeHalfSize * ").concat(s,";")]}).join(`
`),p=r.flatMap(function(t,o){return t.fill?[]:["borderSize_".concat(o+1)]}).join(" + "),v=p||"0.0",_=r.flatMap(function(t,o){return t.fill?["  float borderSize_".concat(o+1," = fillBorderSize;")]:[]}).join(`
`),m=r.map(function(t,o){return"  float boundary_".concat(o+1," = boundary_").concat(o," - borderSize_").concat(o+1,";")}).join(`
`),l=r.map(function(t,o){var c=t.color;return z(c)?"  vec4 borderColor_".concat(o+1," = v_borderColor_").concat(o+1,";"):"  vec4 borderColor_".concat(o+1," = u_borderColor_").concat(o+1,";")}).join(`
`),u=r.map(function(t,o){return"  borderColor_".concat(o+1,`.a *= bias;
  if (borderSize_`).concat(o+1," <= 2.0 * context.aaWidth) { borderColor_").concat(o+1," = ").concat(o===0?"borderColor_1":"borderColor_".concat(o),"; }")}).join(`
`),a=r.map(function(t,o){return o===0?`if (context.sdf > boundary_1) {
    color = borderColor_1;
  } else `:"if (context.sdf > boundary_".concat(o,` - 2.0 * context.aaWidth) {
    color = mix(borderColor_`).concat(o+1,", borderColor_").concat(o,", (context.sdf - boundary_").concat(o,` + 2.0 * context.aaWidth) / (2.0 * context.aaWidth));
  } else if (context.sdf > boundary_`).concat(o+1,`) {
    color = borderColor_`).concat(o+1,`;
  } else `)}).join(""),L=[].concat(f(r.flatMap(function(t,o){var c=t.color;return z(c)?["vec4 v_borderColor_".concat(o+1)]:[]})),f(r.flatMap(function(t,o){var c=t.size;return d(c)?["float v_borderSize_".concat(o+1)]:[]}))),D=r.flatMap(function(t,o){var c=t.color;return T(c)?["vec4 u_borderColor_".concat(o+1)]:[]}),j=[].concat(f(L),f(D)).join(", "),M=d(r[0].size),O=`
vec4 layer_border(`.concat(j,`) {
  const float bias = 255.0 / 254.0;

  // Calculate border sizes (using context.shapeSize and context.pixelSize)
`).concat(i,`
`).concat(M?`
  // Early return if first border size is effectively zero (layer disabled)
  if (borderSize_1 <= context.aaWidth) {
    return vec4(0.0);
  }
`:"",`
  // Calculate fill border size (distribute remaining space)
  // Use inradiusFactor to get actual shape depth from the bounding size
  // For circle/square (inradiusFactor=1.0), this equals shapeSize
  // For triangle (inradiusFactor=0.5), this is half of shapeSize
  float shapeDepth = context.shapeSize * context.inradiusFactor;
  float fillBorderSize = (shapeDepth - (`).concat(v,")) / ").concat(n,`;
`).concat(_,`

  // Calculate cumulative boundaries (from outside to inside in SDF space)
  float boundary_0 = 0.0;  // Shape edge at context.sdf=0
`).concat(m,`

  // Set up colors
`).concat(l,`
`).concat(u,`

  // Select color based on SDF position with antialiasing
  // Note: outer edge AA (context.sdf > 0 transition) is handled by the composed generator's smoothstep
  vec4 color = vec4(0.0);
  `).concat(a,"{ color = borderColor_").concat(r.length,`; }

  return color;
}
`);return O}function H(r){var e,n=(e=r?.borders)!==null&&e!==void 0?e:[];if(n.length===0)return{name:"border",uniforms:[],attributes:[],glsl:"vec4 layer_border() { return vec4(0.0); }"};var i=WebGL2RenderingContext,p=i.UNSIGNED_BYTE,v=i.FLOAT,_=n.flatMap(function(l,u){var a=l.color;return T(a)?[{name:"u_borderColor_".concat(u+1),type:"vec4",value:h(a)}]:[]}),m=[].concat(f(n.flatMap(function(l,u){var a=l.color;return z(a)?[{name:"borderColor_".concat(u+1),size:4,type:p,normalized:!0,source:a.attribute,defaultValue:a.default}]:[]})),f(n.flatMap(function(l,u){var a=l.size;return d(a)?[{name:"borderSize_".concat(u+1),size:1,type:v,source:a.attribute,defaultValue:a.default}]:[]})));return{name:"border",uniforms:_,attributes:m,glsl:G(n)}}var Y="relative",$={borders:F({size:x(.1,{variable:!0}),color:g("#000000",{variable:!0}),mode:E(["relative","pixels"],"relative"),fill:A(!1)})},N=[{size:{attribute:"borderSize",default:.1},color:{attribute:"borderColor"},mode:"relative"},{size:0,color:{attribute:"color"},fill:!0}],k={borders:N,shapeFactory:C},Z="#000000";export{N as DEFAULT_BORDERS,Y as DEFAULT_BORDER_SIZE_MODE,Z as DEFAULT_COLOR,k as DEFAULT_CREATE_NODE_BORDER_OPTIONS,$ as borderSchema,H as layerBorder};
