import { useEffect, useMemo } from "react";
import * as THREE from "three";
import { useFrame, useThree } from "@react-three/fiber";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";

/** Film finish after tone mapping: vignette, a touch of split toning, fine grain. */
const FINISH = {
  uniforms: { tDiffuse: { value: null }, time: { value: 0 } },
  vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: `
    uniform sampler2D tDiffuse; uniform float time; varying vec2 vUv;
    float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
    void main(){
      vec3 c = texture2D(tDiffuse, vUv).rgb;
      float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
      c = mix(c, c * vec3(0.93, 0.98, 1.09), smoothstep(0.35, 0.0, l) * 0.6);
      c = mix(c, c * vec3(1.05, 1.0, 0.94), smoothstep(0.4, 1.0, l) * 0.6);
      vec2 d = vUv - 0.5;
      c *= 1.0 - smoothstep(0.32, 0.86, length(d * vec2(1.05, 1.0))) * 0.62;
      c += (hash(vUv * 917.0 + fract(time) * 61.0) - 0.5) * 0.022;
      gl_FragColor = vec4(c, 1.0);
    }`,
};

export function Effects({ quality }) {
  const { gl, scene, camera, size, viewport } = useThree();
  const ratio = viewport.dpr;
  const composer = useMemo(() => {
    const target = new THREE.WebGLRenderTarget(4, 4, {
      type: THREE.HalfFloatType,
      samples: quality === "high" ? 4 : 2,
    });
    const made = new EffectComposer(gl, target);
    made.addPass(new RenderPass(scene, camera));
    made.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.32, 0.55, 1.05));
    made.addPass(new OutputPass());
    const finish = new ShaderPass(FINISH);
    made.addPass(finish);
    made.finish = finish;
    return made;
  }, [gl, scene, camera, quality]);

  useEffect(() => {
    composer.setPixelRatio(ratio);
    composer.setSize(size.width, size.height);
  }, [composer, size, ratio]);
  useEffect(() => () => composer.dispose(), [composer]);

  useFrame((_, delta) => {
    composer.finish.uniforms.time.value += delta;
    composer.render(delta);
  }, 1);
  return null;
}
