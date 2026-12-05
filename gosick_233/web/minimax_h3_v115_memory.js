import { app } from '../../scripts/app.js';

const EASY = 'gosick_233_MiniMaxH3EasyV115';
const UPSCALE = 'gosick_233_MinimaxH3LatentUpscaler3DV115';
const FIRST = 'gosick_233_ReleaseFirstPassV115';
const SECOND = 'gosick_233_ReleaseBeforeSamplingV115';
const LOADER = 'gosick_233_SecondModelLoaderV115';
const OLD_UPSCALE = 'gosick_233_MinimaxH3LatentUpscaler3D';
const OLD_FIRST = 'NanFengH3ReleaseBeforeLatentUpscale';
const OLD_SECOND = 'NanFengH3ReleaseBeforeSampling';

function ancestors(graph, id, seen = new Set()) {
  if (seen.has(id)) return seen;
  seen.add(id);
  for (const value of Object.values(graph[id]?.inputs || {})) {
    if (Array.isArray(value) && value.length === 2 && typeof value[0] === 'string') ancestors(graph, value[0], seen);
  }
  return seen;
}

export function upgradeV115Prompt(graph) {
  const easy = Object.values(graph).find(n => n.class_type === EASY);
  if (!easy || !Array.isArray(easy.inputs?.h3_bundle)) return;
  let releaseId;
  for (const node of Object.values(graph)) {
    if (![OLD_UPSCALE, UPSCALE].includes(node.class_type)) continue;
    const id = node.inputs?.latent?.[0];
    const release = graph[id];
    if (![OLD_FIRST, FIRST].includes(release?.class_type)) continue;
    node.class_type = UPSCALE;
    release.class_type = FIRST;
    release.inputs.h3_bundle = [...easy.inputs.h3_bundle];
    releaseId = id;
  }
  if (!releaseId) return;
  for (const node of Object.values(graph)) {
    if (![OLD_SECOND, SECOND].includes(node.class_type)) continue;
    node.class_type = SECOND;
    for (const id of ancestors(graph, node.inputs.model?.[0])) {
      const loader = graph[id];
      if (['UNETLoader', LOADER].includes(loader?.class_type)) {
        loader.class_type = LOADER;
        loader.inputs.first_pass_finished = [releaseId, 1];
      }
    }
  }
}

export function upgradeV115Workflow(data) {
  const easy = data.nodes?.find(n => n.type === EASY);
  if (!easy || !Array.isArray(data.links)) return;
  const byId = new Map(data.nodes.map(n => [n.id, n]));
  const links = new Map(data.links.map(link => [link[0], link]));
  const bundleLink = links.get(easy.inputs?.find(input => input.name === 'h3_bundle')?.link);
  if (!bundleLink) return;
  const rename = (node, type, title) => {
    node.type = type;
    node.properties ||= {};
    node.properties['Node name for S&R'] = type;
    delete node.properties.cnr_id;
    if (title) node.title = title;
  };
  const connect = (source, outputSlot, target, inputName, type) => {
    target.inputs ||= [];
    let inputSlot = target.inputs.findIndex(input => input.name === inputName);
    if (inputSlot < 0) {
      inputSlot = target.inputs.length;
      target.inputs.push({ name: inputName, type, link: null });
    }
    if (target.inputs[inputSlot].link != null) return;
    const id = Math.max(data.last_link_id || 0, ...data.links.map(link => link[0])) + 1;
    const link = [id, source.id, outputSlot, target.id, inputSlot, type];
    data.last_link_id = id;
    data.links.push(link);
    links.set(id, link);
    target.inputs[inputSlot].link = id;
    source.outputs[outputSlot].links ||= [];
    source.outputs[outputSlot].links.push(id);
  };
  let release;
  for (const node of data.nodes) {
    if (![OLD_UPSCALE, UPSCALE].includes(node.type)) continue;
    const input = links.get(node.inputs?.find(i => i.name === 'latent')?.link);
    const first = byId.get(input?.[1]);
    if (![OLD_FIRST, FIRST].includes(first?.type)) continue;
    rename(node, UPSCALE);
    rename(first, FIRST, '一采模型内存/显存释放 v1.15');
    first.outputs[1] ||= { name: 'first_pass_finished', type: 'STRING', links: [] };
    first.size = [Math.max(first.size?.[0] || 270, 290), Math.max(first.size?.[1] || 70, 90)];
    connect(byId.get(bundleLink[1]), bundleLink[2], first, 'h3_bundle', 'MINIMAX_H3_BUNDLE');
    release = first;
  }
  if (!release) return;
  for (const node of data.nodes) {
    if (![OLD_SECOND, SECOND].includes(node.type)) continue;
    rename(node, SECOND, '二采前显存清理 v1.15');
    const visited = new Set();
    const walk = (id) => {
      if (visited.has(id)) return;
      visited.add(id);
      const ancestor = byId.get(id);
      if (!ancestor) return;
      if (['UNETLoader', LOADER].includes(ancestor.type)) {
        rename(ancestor, LOADER, '二采模型加载（释放一采后）v1.15');
        connect(release, 1, ancestor, 'first_pass_finished', 'STRING');
        ancestor.size = [ancestor.size?.[0] || 450, Math.max(ancestor.size?.[1] || 90, 110)];
        return;
      }
      for (const input of ancestor.inputs || []) walk(links.get(input.link)?.[1]);
    };
    walk(links.get(node.inputs?.find(i => i.name === 'model')?.link)?.[1]);
  }
}

app.registerExtension({
  name: 'gosick_233.minimax_h3_v115_memory',
  beforeConfigureGraph(data) { upgradeV115Workflow(data); },
});
