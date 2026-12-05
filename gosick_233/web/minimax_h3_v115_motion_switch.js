import { app } from '../../scripts/app.js';

const TYPE = 'gosick_233_H3MotionBlurSwitchV115';
const EASY = 'gosick_233_MiniMaxH3EasyV115';
const REFINER = 'gosick_233_H3SigmaRefiner';
const LABELS = ['一采高动态减少模糊', '二采高动态减少模糊'];
const SAMPLERS = ['SamplerCustomAdvanced', 'gosick_233_H3TiledSampler'];
const TARGET_KEYS = ['first_refiner_id', 'second_refiner_id'];
// Native workflow modes: execute=0, bypass=4. Newer LiteGraph builds do
// not expose BYPASS on the global LiteGraph object.
const ACTIVE_MODE = 0;
const BYPASS_MODE = 4;

function linkFrom(graph, input) {
  return graph.links?.[input?.link] || graph.links?.get?.(input?.link);
}

function connectedRefiner(graph, branch) {
  for (const sampler of graph._nodes || []) {
    if (![sampler.type, sampler.comfyClass].includes(SAMPLERS[branch])) continue;
    let input = sampler.inputs?.find(item => item.name === 'sigmas');
    const visited = new Set();
    while (input) {
      const link = linkFrom(graph, input);
      const source = graph.getNodeById(link?.origin_id);
      if (!source || visited.has(source.id)) break;
      if ([source.type, source.comfyClass].includes(REFINER)) return source;
      visited.add(source.id);
      input = source.inputs?.find(item => item.name === 'sigmas');
    }
  }
  return null;
}

export function addMotionSwitchToWorkflow(data) {
  const easy = data.nodes?.find(node => node.type === EASY);
  if (!easy || data.nodes.some(node => node.type === TYPE)) return;
  const byId = new Map(data.nodes.map(node => [node.id, node]));
  const links = new Map((data.links || []).map(link => [link[0], link]));
  const find = branch => {
    for (const sampler of data.nodes.filter(node => node.type === SAMPLERS[branch])) {
      let input = sampler.inputs?.find(item => item.name === 'sigmas');
      const seen = new Set();
      while (input) {
        const source = byId.get(links.get(input.link)?.[1]);
        if (!source || seen.has(source.id)) break;
        if (source.type === REFINER) return source;
        seen.add(source.id);
        input = source.inputs?.find(item => item.name === 'sigmas');
      }
    }
    return null;
  };
  const targets = [find(0), find(1)];
  if (!targets.every(Boolean)) return;
  const id = Math.max(data.last_node_id || 0, ...data.nodes.map(node => Number(node.id) || 0)) + 1;
  const width = 310, height = 80;
  const positions = [
    [easy.pos[0] + easy.size[0] + 40, easy.pos[1] + easy.size[1] - 110],
    [easy.pos[0], easy.pos[1] + easy.size[1] + 50],
  ];
  const position = positions.find(([x, y]) => !data.nodes.some(node => {
    const [nx, ny] = node.pos || [0, 0];
    const [nw, nh] = node.size || [200, 80];
    return x < nx + nw + 10 && x + width + 10 > nx && y - 30 < ny + nh + 10 && y + height + 10 > ny - 30;
  })) || positions[1];
  data.nodes.push({
    id, type: TYPE, title: '高动态减少模糊开关', pos: position, size: [width, height],
    flags: {}, order: data.nodes.length, mode: 0, inputs: [], outputs: [],
    properties: { 'Node name for S&R': TYPE, first_refiner_id: targets[0].id, second_refiner_id: targets[1].id },
    widgets_values: targets.map(target => target.mode === 0),
  });
  data.last_node_id = id;
}

function target(branch) {
  if (!this.graph) return null;
  const bound = this.graph.getNodeById(this.properties[TARGET_KEYS[branch]]);
  if ([bound?.type, bound?.comfyClass].includes(REFINER)) return bound;
  const found = connectedRefiner(this.graph, branch);
  if (found) this.properties[TARGET_KEYS[branch]] = found.id;
  return found;
}

function syncFromTargets() {
  this.widgets?.forEach((widget, branch) => {
    const refiner = this.target(branch);
    widget.value = refiner?.mode === ACTIVE_MODE;
    widget.disabled = !refiner;
  });
}

function toggleTarget(branch, enabled) {
  if (!this.graph || app.configuringGraph) return;
  const refiner = this.target(branch);
  if (!refiner) { this.syncFromTargets(); return; }
  this.graph.beforeChange?.();
  // Bypass preserves the original SIGMAS link; disabling execution would cut it.
  refiner.mode = enabled ? ACTIVE_MODE : BYPASS_MODE;
  refiner.setDirtyCanvas?.(true, true);
  this.syncFromTargets();
  this.graph.afterChange?.();
  this.graph.change?.();
  this.setDirtyCanvas?.(true, true);
}

app.registerExtension({
  name: 'gosick_233.minimax_h3_v115_motion_switch',
  beforeConfigureGraph(data) { addMotionSwitchToWorkflow(data); },
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== TYPE) return;
    const proto = nodeType.prototype;
    Object.assign(proto, { target, syncFromTargets, toggleTarget });

    const created = proto.onNodeCreated;
    proto.onNodeCreated = function (...args) {
      const result = created?.apply(this, args);
      // Registered by the same Python plugin as the other gosick_233 nodes.
      // The controller itself has no sampling work to send to the backend.
      this.isVirtualNode = true;
      this.serialize_widgets = true;
      this.properties ||= {};
      this.properties['Node name for S&R'] = TYPE;
      LABELS.forEach((label, branch) => {
        const widget = this.widgets.find(item => item.name === label);
        if (!widget) return;
        widget.options = { ...widget.options, on: '开', off: '关' };
        const callback = widget.callback;
        widget.callback = (value, ...rest) => {
          callback?.call(widget, value, ...rest);
          this.toggleTarget(branch, value);
        };
      });
      this.size = [310, 80];
      return result;
    };

    for (const hook of ['onAdded', 'onConfigure']) {
      const original = proto[hook];
      proto[hook] = function (...args) {
        const result = original?.apply(this, args);
        setTimeout(() => this.syncFromTargets(), 0);
        return result;
      };
    }
    const draw = proto.onDrawBackground;
    proto.onDrawBackground = function (...args) {
      this.syncFromTargets();
      return draw?.apply(this, args);
    };
    const serialize = proto.onSerialize;
    proto.onSerialize = function (info, ...args) {
      const result = serialize?.call(this, info, ...args);
      this.syncFromTargets();
      info.widgets_values = this.widgets.map(widget => Boolean(widget.value));
      return result;
    };
  },
});
