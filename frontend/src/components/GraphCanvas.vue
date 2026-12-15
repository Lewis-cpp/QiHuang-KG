<script setup lang="ts">
import cytoscape, { type Core, type ElementDefinition } from 'cytoscape'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Canvas } from '../graph'
import { cssVar, relationStyles, typeStyles } from '../graph'

export type Selection = { kind: 'node' | 'edge'; id: string } | null

const props = defineProps<{ canvas: Canvas; centerId: string; selected: Selection; overlayEdges: Set<string> }>()
const emit = defineEmits<{ node: [id: string]; edge: [id: string] }>()
const container = ref<HTMLElement | null>(null)
let cy: Core | null = null
let resizeObserver: ResizeObserver | null = null
let lastCenterId = ''

const FIT_PADDING = 56

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

function elements(): ElementDefinition[] {
  const fallbackNodeColor = cssVar('--qh-kind-medicinal_property-node', '#4B5C56')
  const fallbackEdgeColor = cssVar('--qh-ink-muted', '#56655E')

  const nodes = [...props.canvas.nodes.values()].map(n => ({
    group: 'nodes' as const,
    data: {
      id: n.id,
      label: n.label,
      color: typeStyles[n.type]?.color ?? fallbackNodeColor,
      shape: typeStyles[n.type]?.shape ?? 'ellipse',
    },
    classes: [
      n.id === props.centerId ? 'center' : '',
      props.canvas.expanded.has(n.id) ? 'expanded' : '',
    ].filter(Boolean).join(' '),
  }))
  const edges = [...props.canvas.edges.values()].map(e => {
    const style = relationStyles[e.relation]
    const color = style ? style.color : fallbackEdgeColor
    const dash = style?.dash ?? []
    return {
      group: 'edges' as const,
      data: {
        id: e.id,
        source: e.source_id,
        target: e.target_id,
        color,
        dash: dash.length ? dash : [1, 0],
      },
      classes: [
        props.overlayEdges.has(e.id) ? 'path-added' : '',
        dash.length ? 'dashed' : '',
        e.quality_state === 'conflicting' ? 'conflicting' : '',
      ].filter(Boolean).join(' '),
    }
  })
  return [...nodes, ...edges]
}

function buildStylesheet(): cytoscape.StylesheetJson {
  const ink = cssVar('--qh-ink', '#1B2420')
  const surface = cssVar('--qh-surface', '#FFFEFA')
  const bgSubtle = cssVar('--qh-bg-subtle', '#EFECE3')
  const primary = cssVar('--qh-primary', '#164C43')
  const seal = cssVar('--qh-seal', '#B83B2B')
  const amber = cssVar('--qh-amber', '#965D14')
  const focusRing = cssVar('--qh-focus-ring', '#9E6B30')
  const warnBg = cssVar('--qh-warn-bg', '#FDF6E7')
  const warnBorder = cssVar('--qh-warn-border', '#E5CD9B')
  const fontSans = cssVar('--qh-font-sans', '"Noto Sans CJK SC", "PingFang SC", sans-serif')
  const fontSerif = cssVar('--qh-font-serif', '"Noto Serif CJK SC", "Source Han Serif SC", Georgia, serif')

  return [
    {
      selector: 'node',
      style: {
        'background-color': 'data(color)',
        shape: 'data(shape)' as any,
        width: 28,
        height: 28,
        label: 'data(label)',
        'font-size': 12,
        'font-family': fontSans,
        color: ink,
        'text-valign': 'bottom',
        'text-margin-y': 5,
        'text-wrap': 'ellipsis',
        'text-max-width': '132px',
        'text-background-color': surface,
        'text-background-opacity': 0.9,
        'text-background-shape': 'roundrectangle',
        'text-background-padding': '2px',
        'text-border-width': 0,
        'border-width': 2,
        'border-style': 'solid',
        'border-color': surface,
        'overlay-opacity': 0,
        'underlay-opacity': 0,
      },
    },
    {
      selector: 'node.expanded',
      style: {
        width: 30,
        height: 30,
        'border-width': 3,
        'border-color': warnBorder,
      },
    },
    {
      selector: 'node.center',
      style: {
        width: 34,
        height: 34,
        'font-size': 13,
        'font-weight': 700,
        'font-family': fontSerif,
        'text-background-color': bgSubtle,
        'text-background-opacity': 0.94,
        'text-background-padding': '3px',
        'border-width': 4,
        'border-style': 'solid',
        'border-color': focusRing,
        'underlay-color': focusRing,
        'underlay-opacity': 0.14,
        'underlay-padding': 5,
        'z-index': 12,
      },
    },
    {
      selector: 'node:selected',
      style: {
        'border-width': 3.5,
        'border-color': primary,
        'underlay-color': primary,
        'underlay-opacity': 0.18,
        'underlay-padding': 6,
        'overlay-opacity': 0,
        'z-index': 25,
      },
    },
    {
      selector: 'node.center:selected',
      style: {
        'border-width': 4.5,
        'border-style': 'solid',
        'border-color': primary,
        'underlay-color': primary,
        'underlay-opacity': 0.2,
        'underlay-padding': 7,
        'z-index': 26,
      },
    },
    {
      selector: 'edge',
      style: {
        width: 1.8,
        'line-color': 'data(color)',
        'target-arrow-color': 'data(color)',
        'target-arrow-shape': 'triangle-backcurve',
        'arrow-scale': 0.92,
        'curve-style': 'bezier',
        opacity: 0.84,
        'overlay-opacity': 0,
        'underlay-opacity': 0,
      },
    },
    {
      selector: 'edge.dashed',
      style: {
        'line-style': 'dashed',
        'line-dash-pattern': 'data(dash)' as any,
      },
    },
    {
      selector: 'edge.conflicting',
      style: {
        width: 2.6,
        label: '⚠',
        'font-size': 12,
        color: amber,
        'text-background-color': warnBg,
        'text-background-opacity': 0.95,
        'text-background-shape': 'roundrectangle',
        'text-background-padding': '2px',
        'text-border-width': 1,
        'text-border-color': warnBorder,
        'text-border-opacity': 1,
      },
    },
    {
      selector: 'edge.path-added',
      style: { 'line-style': 'dashed', 'line-dash-pattern': [6, 4], 'line-color': '#b47824', 'target-arrow-color': '#b47824', width: 2.4 },
    },
    {
      selector: 'node.quiet',
      style: { 'min-zoomed-font-size': 18 },
    },
    {
      selector: 'node.quiet.spotlight-active, node.quiet.spotlight-neighbor, node.quiet:selected',
      style: { 'min-zoomed-font-size': 0 },
    },
    {
      selector: 'edge:selected',
      style: {
        width: 3.4,
        opacity: 1,
        'line-color': seal,
        'target-arrow-color': seal,
        'underlay-color': seal,
        'underlay-opacity': 0.16,
        'underlay-padding': 4,
        'overlay-opacity': 0,
        'z-index': 24,
      },
    },
    {
      selector: 'node.spotlight-dim',
      style: {
        opacity: 0.22,
      },
    },
    {
      selector: 'edge.spotlight-dim',
      style: {
        opacity: 0.11,
      },
    },
    {
      selector: 'edge.spotlight-neighbor',
      style: {
        width: 2.6,
        opacity: 1,
        'z-index': 18,
      },
    },
    {
      selector: 'node.spotlight-neighbor',
      style: {
        'underlay-color': primary,
        'underlay-opacity': 0.14,
        'underlay-padding': 5,
        'z-index': 19,
      },
    },
    {
      selector: 'node.spotlight-active',
      style: {
        'underlay-color': primary,
        'underlay-opacity': 0.2,
        'underlay-padding': 6,
        'z-index': 22,
      },
    },
  ]
}

function clearSpotlight() {
  if (!cy) return
  cy.batch(() => {
    cy!.elements().removeClass('spotlight-active spotlight-neighbor spotlight-dim')
  })
}

function runLayout(options: { fit?: boolean; smooth?: boolean; lockNodes?: cytoscape.NodeCollection } = {}) {
  if (!cy) return
  const instance = cy
  if (pendingZoom !== null) cancelZoom()
  const { fit = true, smooth = false, lockNodes } = options
  const animate = smooth && !prefersReducedMotion() ? 'end' : false
  if (lockNodes && lockNodes.nonempty()) lockNodes.lock()
  const ly = instance.layout({
    name: 'cose',
    animate,
    animationDuration: animate ? 260 : undefined,
    animationEasing: animate ? 'ease-out-cubic' : undefined,
    randomize: false,
    fit,
    padding: FIT_PADDING,
    nodeRepulsion: () => 68000,
    idealEdgeLength: () => 126,
    nodeOverlap: 24,
    gravity: 0.22,
    numIter: 2500,
    componentSpacing: 84,
  } as cytoscape.LayoutOptions)
  ly.one('layoutstop', () => {
    instance.nodes().unlock()
  })
  ly.run()
  if (!animate) instance.nodes().unlock()
}

function sync() {
  if (!cy) return
  const instance = cy
  const wanted = new Map(elements().map(e => [e.data.id as string, e]))
  const centerChanged = lastCenterId !== props.centerId
  lastCenterId = props.centerId

  clearSpotlight()
  instance.nodes().unlock()

  let removedAny = false
  let addedNodesCount = 0
  let addedEdgesCount = 0
  let keptNodes = instance.collection() as cytoscape.NodeCollection

  instance.batch(() => {
    instance.elements().forEach(el => {
      if (!wanted.has(el.id())) {
        el.remove()
        removedAny = true
      }
    })
    keptNodes = instance.nodes()

    const added: ElementDefinition[] = []
    for (const [id, def] of wanted) {
      const existing = instance.getElementById(id)
      if (existing.nonempty()) existing.classes(def.classes as string)
      else added.push(def)
    }

    // Group new neighbor nodes by their existing anchor node and seed them radially so expansion is calm and legible.
    const addedNodes = added.filter(d => d.group === 'nodes')
    const addedEdges = added.filter(d => d.group === 'edges')
    addedNodesCount = addedNodes.length
    addedEdgesCount = addedEdges.length

    const byAnchor = new Map<string, ElementDefinition[]>()
    for (const def of addedNodes) {
      const nodeId = def.data.id as string
      const anchorEl = [...props.canvas.edges.values()]
        .map(e => (e.source_id === nodeId ? e.target_id : e.target_id === nodeId ? e.source_id : null))
        .map(id => (id ? instance.getElementById(id) : null))
        .find(el => el && el.nonempty())
      const key = anchorEl ? anchorEl.id() : '__root__'
      const bucket = byAnchor.get(key) ?? []
      bucket.push(def)
      byAnchor.set(key, bucket)
    }

    for (const [anchorKey, group] of byAnchor) {
      const anchorEl = anchorKey !== '__root__' ? instance.getElementById(anchorKey) : null
      const at = anchorEl && anchorEl.nonempty()
        ? anchorEl.position()
        : { x: instance.width() / 2 || 0, y: instance.height() / 2 || 0 }
      const radius = anchorEl && anchorEl.nonempty() ? Math.min(110, 68 + group.length * 2.2) : 48
      group.forEach((def, idx) => {
        if (group.length === 1 && (!anchorEl || !anchorEl.nonempty())) {
          def.position = { x: at.x, y: at.y }
          return
        }
        const angle = (2 * Math.PI * idx) / Math.max(group.length, 1) - Math.PI / 2
        def.position = {
          x: at.x + Math.cos(angle) * radius,
          y: at.y + Math.sin(angle) * radius,
        }
      })
    }

    if (added.length) instance.add([...addedNodes, ...addedEdges])
  })

  const changed = removedAny || addedNodesCount > 0 || addedEdgesCount > 0
  if (changed) {
    const isIncrementalExpansion = !centerChanged && !removedAny && keptNodes.length > 1 && addedNodesCount > 0
    if (isIncrementalExpansion) {
      runLayout({ fit: true, smooth: true, lockNodes: keptNodes })
    } else {
      runLayout({ fit: true, smooth: false })
    }
  }
  highlight()
}

function highlight() {
  if (!cy) return
  cy.elements(':selected').unselect()
  if (props.selected) cy.getElementById(props.selected.id).select()
  const nodes = cy.nodes()
  nodes.removeClass('quiet')
  if (nodes.length > 27) {
    const chosen = cy.elements(':selected')
    const nearby = props.selected?.kind === 'edge' ? chosen.edges().connectedNodes() : chosen.nodes().neighborhood().nodes()
    const visible = chosen.union(nearby.slice(0, 12)).union(cy.nodes('.center'))
    nodes.difference(visible).addClass('quiet')
  }
}

// Accumulate rapid taps from the requested scale. A direct gesture takes over immediately.
let pendingZoom: number | null = null
const zoomPercent = ref(100)
function cancelZoom() {
  pendingZoom = null
  cy?.stop(true)
}

function zoomBy(factor: number) {
  if (!cy) return
  const target = Math.min(cy.maxZoom(), Math.max(cy.minZoom(), (pendingZoom ?? cy.zoom()) * factor))
  cancelZoom()
  const center = { x: cy.width() / 2, y: cy.height() / 2 }
  if (prefersReducedMotion()) {
    cy.zoom({ level: target, renderedPosition: center })
    return
  }
  pendingZoom = target
  cy.animate({
    zoom: { level: target, renderedPosition: center },
    duration: 195,
    complete: () => { if (pendingZoom === target) pendingZoom = null },
    easing: 'ease-out-cubic',
  })
}

function fit() {
  if (!cy) return
  cancelZoom()
  if (prefersReducedMotion()) {
    cy.fit(undefined, FIT_PADDING)
    return
  }
  cy.animate({
    fit: { eles: cy.elements(), padding: FIT_PADDING },
    duration: 180,
    easing: 'ease-out-cubic',
  })
}

function resetView() {
  if (!cy) return
  clearSpotlight()
  cy.nodes().unlock()
  runLayout({ fit: true, smooth: !prefersReducedMotion() })
}

onMounted(() => {
  cy = cytoscape({
    container: container.value,
    style: buildStylesheet(),
    minZoom: 0.22,
    maxZoom: 3.2,
    wheelSensitivity: 0.25,
    boxSelectionEnabled: false,
    autounselectify: false,
    selectionType: 'single',
  })

  cy.on('zoom', () => { if (cy) zoomPercent.value = Math.round(cy.zoom() * 100) })
  cy.on('tapstart scrollzoom pinchzoom', () => { if (pendingZoom !== null) cancelZoom() })
  cy.on('tap', 'node', event => emit('node', event.target.id()))
  cy.on('tap', 'edge', event => emit('edge', event.target.id()))

  cy.on('mouseover', 'node', event => {
    if (!cy) return
    if (container.value) container.value.style.cursor = 'pointer'
    const hovered = event.target
    const hood = hovered.closedNeighborhood()
    cy.batch(() => {
      cy!.elements().removeClass('spotlight-active spotlight-neighbor spotlight-dim')
      cy!.elements().not(hood).addClass('spotlight-dim')
      const neighbors = hood.not(hovered)
      neighbors.edges().addClass('spotlight-neighbor')
      neighbors.nodes().slice(0, 12).addClass('spotlight-neighbor')
      hovered.addClass('spotlight-active')
    })
  })

  cy.on('mouseout', 'node', () => {
    if (container.value) container.value.style.cursor = ''
    clearSpotlight()
  })

  cy.on('mouseover', 'edge', () => {
    if (container.value) container.value.style.cursor = 'pointer'
  })

  cy.on('mouseout', 'edge', () => {
    if (container.value) container.value.style.cursor = ''
  })

  if (typeof ResizeObserver !== 'undefined' && container.value) {
    let width = container.value.clientWidth
    let height = container.value.clientHeight
    resizeObserver = new ResizeObserver(() => {
      const el = container.value
      if (!el || !cy || !el.clientWidth || !el.clientHeight) return
      if (width === el.clientWidth && height === el.clientHeight) return
      width = el.clientWidth
      height = el.clientHeight
      cancelZoom()
      cy.resize()
      cy.fit(undefined, FIT_PADDING)
    })
    resizeObserver.observe(container.value)
  }

  sync()
})

watch(() => props.canvas, sync)
watch(() => props.selected, highlight)

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
  cy?.destroy()
  cy = null
})

defineExpose({
  zoomPercent,
  zoomIn: () => zoomBy(1.25),
  zoomOut: () => zoomBy(0.8),
  fit,
  resetView,
  relayout: resetView,
})
</script>

<template>
  <div
    ref="container"
    class="graph-canvas"
    role="img"
    aria-label="关系图画布；下方可展开关系列表并用键盘操作。"
  ></div>
</template>

<style scoped>
.graph-canvas {
  width: 100%;
  height: 580px;
  background-color: var(--qh-surface);
  background-image: radial-gradient(rgba(22, 76, 67, 0.075) 1px, transparent 1px);
  background-size: 24px 24px;
  background-position: 12px 12px;
  touch-action: none;
}

@media (max-width: 960px) {
  .graph-canvas {
    height: 440px;
  }
}
</style>
