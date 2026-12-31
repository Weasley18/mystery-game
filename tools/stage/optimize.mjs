/** Compresses exported models for the web: node optimize.mjs room judge vale ... */
import fs from "node:fs";
import { NodeIO } from "@gltf-transform/core";
import { ALL_EXTENSIONS } from "@gltf-transform/extensions";
import { dedup, meshopt, prune, textureCompress, weld } from "@gltf-transform/functions";
import { MeshoptEncoder } from "meshoptimizer";
import sharp from "sharp";

const WORK = process.env.STAGE_WORK ?? "stage-work";
const OUT = process.env.STAGE_OUT ?? "frontend/public/stage";
await MeshoptEncoder.ready;
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ "meshopt.encoder": MeshoptEncoder });

for (const name of process.argv.slice(2)) {
  const isRoom = name === "room";
  const doc = await io.read(`${WORK}/raw/${name}.glb`);
  if (isRoom) {
    // Materials are matched by name in Room.jsx, and the second UV set holds the baked light.
    await doc.transform(
      dedup({ keepUniqueNames: true }), prune({ keepAttributes: true }), weld(),
      meshopt({ encoder: MeshoptEncoder, level: "high", quantizePosition: 16, quantizeNormal: 8, quantizeTexcoord: 16 }),
    );
  } else {
    for (const material of doc.getRoot().listMaterials()) {
      const kind = material.getName();
      if (kind.startsWith("opacity")) material.setAlphaMode("MASK").setAlphaCutoff(0.45).setDoubleSided(true);
      else material.setDoubleSided(["robe", "bands"].includes(kind));
      material.setMetallicFactor(0);
    }
    await doc.transform(
      dedup(), prune(), weld(),
      textureCompress({ encoder: sharp, targetFormat: "webp", quality: 85 }),
      meshopt({ encoder: MeshoptEncoder, level: "high", quantizePosition: 14, quantizeNormal: 10, quantizeTexcoord: 12 }),
    );
  }
  const data = await io.writeBinary(doc);
  const path = isRoom ? `${OUT}/room.glb` : `${OUT}/cast/${name}.glb`;
  fs.writeFileSync(path, data);
  console.log(path, `${Math.round(data.length / 1024)} KB`);
}
