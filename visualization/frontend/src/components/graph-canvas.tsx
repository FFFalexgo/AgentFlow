import { useEffect, useRef, useState } from "react"
import * as d3 from "d3"

import type { ExecutionSnapshot, GraphDocument } from "@/types"

export type DisplayGraph = Pick<GraphDocument, "graph_metadata"> & {
  nodes: Record<
    string,
    Pick<
      GraphDocument["nodes"][string],
      "title" | "category" | "next" | "branches" | "policy_highlights"
    >
  >
}

type GraphCanvasProps = {
  graph: DisplayGraph
  execution: ExecutionSnapshot
  selectedNodeId: string | null
  onSelectNode: (nodeId: string) => void
  nodeStatuses?: Record<string, string>
  focusNodeIds?: string[]
}

type PositionedNode = {
  id: string
  selectNodeId: string
  title: string
  titleLines: string[]
  category: string
  x: number
  y: number
  width: number
  height: number
  status: string
  terminalOutcome?: string
  terminalDescription?: string
}

type Edge = { source: string; target: string; outcomes: string[] }
type TerminalNode = {
  id: string
  sourceId: string
  outcome: string
  description: string
}

const ACTION_NODE_WIDTH = 144
const ACTION_NODE_HEIGHT = 108
const DECIDE_NODE_WIDTH = 190
const NODE_HORIZONTAL_GAP = 48
const NODE_VERTICAL_GAP = 64
const TERMINAL_NODE_SIZE = 120
const TITLE_LINE_HEIGHT = 17
const GRAPH_TOP_OFFSET = 76

function terminalNodeId(source: string, outcome: string) {
  return `terminal:${source}:${outcome}`
}

function graphData(graph: Pick<DisplayGraph, "nodes">) {
  const edges = new Map<string, Edge>()
  const terminalNodes: TerminalNode[] = []
  const addEdge = (source: string, target: string, outcome?: string) => {
    const key = `${source}\u0000${target}`
    const edge = edges.get(key) ?? { source, target, outcomes: [] }
    if (outcome && !edge.outcomes.includes(outcome)) edge.outcomes.push(outcome)
    edges.set(key, edge)
  }
  Object.entries(graph.nodes).forEach(([source, node]) => {
    node.next?.forEach((target) => addEdge(source, target))
    Object.entries(node.branches ?? {}).forEach(([outcome, branch]) => {
      if (branch.next.length === 0) {
        const id = terminalNodeId(source, outcome)
        terminalNodes.push({
          id,
          sourceId: source,
          outcome,
          description: branch.description,
        })
        addEdge(source, id, outcome)
        return
      }
      branch.next.forEach((target) => addEdge(source, target, outcome))
    })
  })
  return { edges: [...edges.values()], terminalNodes }
}

function graphLayers(ids: string[], edges: Edge[]): string[][] {
  const incoming = new Map(ids.map((id) => [id, 0]))
  const targets = new Map(ids.map((id) => [id, [] as string[]]))
  const depth = new Map(ids.map((id) => [id, 0]))

  edges.forEach(({ source, target }) => {
    if (!incoming.has(target)) return
    incoming.set(target, (incoming.get(target) ?? 0) + 1)
    targets.get(source)?.push(target)
  })

  const queue = ids.filter((id) => incoming.get(id) === 0)
  const processed = new Set<string>()
  while (queue.length) {
    const id = queue.shift()!
    processed.add(id)
    targets.get(id)?.forEach((target) => {
      depth.set(
        target,
        Math.max(depth.get(target) ?? 0, (depth.get(id) ?? 0) + 1)
      )
      incoming.set(target, (incoming.get(target) ?? 1) - 1)
      if (incoming.get(target) === 0) queue.push(target)
    })
  }

  let finalDepth = Math.max(0, ...depth.values())
  ids
    .filter((id) => !processed.has(id))
    .forEach((id) => {
      finalDepth += 1
      depth.set(id, finalDepth)
    })

  const layers: string[][] = []
  ids.forEach((id) => {
    const layer = depth.get(id) ?? 0
    if (!layers[layer]) layers[layer] = []
    layers[layer].push(id)
  })
  return layers.filter(Boolean)
}

function wrapTitle(value: string, maxCharacters: number, maxLines?: number) {
  const lines = value
    .trim()
    .split(/\s+/)
    .reduce((lines, word) => {
      const current = lines.at(-1)
      if (!current || `${current} ${word}`.length > maxCharacters) {
        lines.push(word)
      } else {
        lines[lines.length - 1] = `${current} ${word}`
      }
      return lines
    }, [] as string[])
  if (!maxLines || lines.length <= maxLines) return lines
  const visibleLines = lines.slice(0, maxLines)
  visibleLines[maxLines - 1] = `${visibleLines[maxLines - 1]}…`
  return visibleLines
}

function nodeSize(category: string, lineCount: number) {
  if (category === "terminal") {
    return { width: TERMINAL_NODE_SIZE, height: TERMINAL_NODE_SIZE }
  }
  if (category !== "decide") {
    return { width: ACTION_NODE_WIDTH, height: ACTION_NODE_HEIGHT }
  }
  return {
    width: DECIDE_NODE_WIDTH,
    height: 112 + Math.max(0, lineCount - 2) * TITLE_LINE_HEIGHT,
  }
}

function nodePath(category: string, width: number, height: number) {
  const halfWidth = width / 2
  if (category === "decide") {
    return `M${halfWidth},0 L${width},${height / 2} L${halfWidth},${height} L0,${height / 2} Z`
  }
  if (category === "terminal") {
    const radius = width / 2
    return `M${radius},0 A${radius},${radius} 0 1 1 ${radius},${height} A${radius},${radius} 0 1 1 ${radius},0 Z`
  }
  if (category === "observe") {
    return `M12,0 H${width - 16} L${width},16 V${height - 12} Q${width},${height} ${width - 12},${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
  }
  return `M12,0 H${width - 12} Q${width},0 ${width},12 V${height - 12} Q${width},${height} ${width - 12},${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
}

function displayOutcome(outcome: string) {
  return outcome.replaceAll("_", " ")
}

function terminalTitle(outcome: string) {
  const acronyms = new Set(["bmo", "can", "fist", "man", "nccs"])
  return outcome
    .split("_")
    .filter((word) => word !== "end")
    .map((word) =>
      acronyms.has(word)
        ? word.toUpperCase()
        : `${word.charAt(0).toUpperCase()}${word.slice(1)}`
    )
    .join(" ")
}

function positionNodes(nodeRows: PositionedNode[][], edges: Edge[]) {
  const positions = new Map<string, PositionedNode>()
  const nodes: PositionedNode[] = []
  let nextLayerTop = 0

  nodeRows.forEach((layer, layerIndex) => {
    const layerHeight = Math.max(...layer.map((item) => item.height))
    const layerCenterY = nextLayerTop + layerHeight / 2
    nextLayerTop += layerHeight + NODE_VERTICAL_GAP
    const horizontalGap = layer.length > 4 ? 32 : NODE_HORIZONTAL_GAP
    const desiredXs = new Map<string, number[]>()

    if (layerIndex > 0) {
      const layerIds = new Set(layer.map((item) => item.id))
      positions.forEach((source) => {
        const children = edges
          .filter(
            (edge) => edge.source === source.id && layerIds.has(edge.target)
          )
          .map((edge) => layer.find((item) => item.id === edge.target)!)
          .sort((left, right) =>
            left.category === right.category
              ? 0
              : left.category === "terminal"
                ? -1
                : 1
          )
        if (!children.length) return
        const childrenWidth =
          children.reduce((total, child) => total + child.width, 0) +
          Math.max(0, children.length - 1) * horizontalGap
        let nextLeft = source.x - childrenWidth / 2
        children.forEach((child) => {
          const childCenter = nextLeft + child.width / 2
          desiredXs.set(child.id, [
            ...(desiredXs.get(child.id) ?? []),
            childCenter,
          ])
          nextLeft += child.width + horizontalGap
        })
      })
    }

    const desiredX = (item: PositionedNode) => {
      const values = desiredXs.get(item.id)
      if (!values?.length) return 0
      return values.reduce((total, value) => total + value, 0) / values.length
    }
    const orderedLayer = [...layer].sort(
      (left, right) => desiredX(left) - desiredX(right)
    )
    let previousRight = Number.NEGATIVE_INFINITY
    orderedLayer.forEach((item, index) => {
      const desired = layerIndex === 0 ? index * 240 : desiredX(item)
      const x = Math.max(
        desired,
        previousRight + horizontalGap + item.width / 2
      )
      const positioned = { ...item, x, y: layerCenterY }
      previousRight = x + item.width / 2
      positions.set(item.id, positioned)
      nodes.push(positioned)
    })
  })

  return nodes
}

export function GraphCanvas({
  graph,
  execution,
  selectedNodeId,
  onSelectNode,
  nodeStatuses,
  focusNodeIds,
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const transformRef = useRef(d3.zoomIdentity)
  const graphIdRef = useRef("")
  const canvasWidthRef = useRef(0)
  const focusKeyRef = useRef("")
  const [size, setSize] = useState({ width: 0, height: 0 })

  useEffect(() => {
    if (!containerRef.current) return
    const observer = new ResizeObserver(([entry]) => {
      setSize({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      })
    })
    observer.observe(containerRef.current)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!svgRef.current || !size.width || !size.height) return
    const svg = d3.select(svgRef.current)
    svg.selectAll("defs").remove()

    const { edges, terminalNodes } = graphData(graph)
    const terminalLookup = new Map(
      terminalNodes.map((terminal) => [terminal.id, terminal])
    )
    const layers = graphLayers(
      [...Object.keys(graph.nodes), ...terminalLookup.keys()],
      edges
    )
    const history = new Map(
      execution.history.map((entry) => [entry.node_id, entry.status])
    )
    const historyEntries = new Map(
      execution.history.map((entry) => [entry.node_id, entry])
    )
    const nodeRows: PositionedNode[][] = layers.map((layer) =>
      layer.map((id) => {
        const terminal = terminalLookup.get(id)
        if (terminal) {
          const sourceEntry = historyEntries.get(terminal.sourceId)
          const title = terminalTitle(terminal.outcome)
          return {
            id,
            selectNodeId: terminal.sourceId,
            title,
            titleLines: wrapTitle(title, 16, 3),
            category: "terminal",
            x: 0,
            y: 0,
            ...nodeSize("terminal", 0),
            status:
              sourceEntry?.status === "completed" &&
              sourceEntry.result?.outcome === terminal.outcome
                ? "completed"
                : "pending",
            terminalOutcome: terminal.outcome,
            terminalDescription: terminal.description,
          }
        }
        const graphNode = graph.nodes[id]
        const category = graphNode.category
        const title = graphNode.title
        const titleLines = wrapTitle(
          title,
          category === "decide" ? 16 : category === "observe" ? 16 : 18
        )
        const dimensions = nodeSize(category, titleLines.length)
        return {
          id,
          selectNodeId: id,
          title,
          titleLines,
          category,
          x: 0,
          y: 0,
          ...dimensions,
          status:
            nodeStatuses?.[id] ??
            (execution.current_node_id === id
              ? "running"
              : (history.get(id) ?? "pending")),
        }
      })
    )
    const nodes = positionNodes(nodeRows, edges)
    const positions = new Map(nodes.map((node) => [node.id, node]))
    // Active D3 gestures retain this layer through selection and resize redraws.
    const root = svg
      .selectAll<SVGGElement, null>("g.graph-root")
      .data([null])
      .join("g")
      .attr("class", "graph-root")
    root.selectAll("*").remove()

    const definitions = svg.append("defs")
    definitions
      .append("marker")
      .attr("id", "graph-arrow")
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 9)
      .attr("markerWidth", 6)
      .attr("markerHeight", 6)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")

    const edgePaths = root
      .append("g")
      .attr("class", "graph-edges")
      .selectAll("path")
      .data(edges)
      .join("path")
      .attr("class", (edge) => {
        const sourceStatus = positions.get(edge.source)?.status
        const targetStatus = positions.get(edge.target)?.status
        if (
          nodeStatuses &&
          (sourceStatus === "skipped" || targetStatus === "skipped")
        )
          return "is-skipped"
        if (
          targetStatus === "running" &&
          (!nodeStatuses ||
            sourceStatus === "visited" ||
            sourceStatus === "completed")
        )
          return "is-active"
        if (sourceStatus === "completed" && targetStatus === "completed") {
          return "is-completed"
        }
        return null
      })
      .attr("d", (edge) => {
        const source = positions.get(edge.source)!
        const target = positions.get(edge.target)!
        const startX = source.x
        const startY = source.y + source.height / 2
        const endX = target.x
        const endY = target.y - target.height / 2
        const middleY = startY + (endY - startY) / 2
        return `M${startX},${startY} C${startX},${middleY} ${endX},${middleY} ${endX},${endY}`
      })
      .attr("marker-end", "url(#graph-arrow)")

    edgePaths
      .append("title")
      .text((edge) => edge.outcomes.map(displayOutcome).join("\n"))

    const node = root
      .append("g")
      .attr("class", "graph-nodes")
      .selectAll<SVGGElement, PositionedNode>("g")
      .data(nodes)
      .join("g")
      .attr("class", (item) =>
        [
          "graph-node",
          item.category === "terminal" ? "is-terminal" : "",
          `is-${item.status}`,
          item.id === selectedNodeId ? "is-selected" : "",
        ].join(" ")
      )
      .attr("data-node-id", (item) => item.id)
      .attr("data-source-node-id", (item) => item.selectNodeId)
      .attr("role", "button")
      .attr("tabindex", 0)
      .attr("aria-label", (item) =>
        item.category === "terminal"
          ? `${item.title}, terminal, ${item.status}. ${item.terminalDescription}`
          : `${item.title}, ${item.category}, ${item.status}`
      )
      .attr(
        "transform",
        (item) =>
          `translate(${item.x - item.width / 2},${item.y - item.height / 2})`
      )
      .on("click", (event: MouseEvent, item) => {
        // The second click must not select a node moved under the pointer.
        if (event.detail < 2) onSelectNode(item.id)
      })
      .on("keydown", (event: KeyboardEvent, item) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault()
          onSelectNode(item.id)
        }
      })

    node
      .append("path")
      .attr("class", (item) => `graph-node-shape is-${item.category}`)
      .attr("d", (item) => nodePath(item.category, item.width, item.height))
    node
      .append("circle")
      .attr("class", "graph-node-signal")
      .attr("cx", (item) =>
        item.category === "decide" ? 68 : item.category === "terminal" ? 30 : 18
      )
      .attr("cy", (item) =>
        item.category === "decide" ? 30 : item.category === "terminal" ? 28 : 19
      )
      .attr("r", 3)
    node
      .append("text")
      .attr("class", "graph-node-category")
      .attr("x", (item) =>
        item.category === "decide" ? 78 : item.category === "terminal" ? 40 : 28
      )
      .attr("y", (item) =>
        item.category === "decide" ? 33 : item.category === "terminal" ? 31 : 22
      )
      .text((item) => item.category)
    node
      .append("text")
      .attr("class", "graph-node-title")
      .attr("x", (item) => item.width / 2)
      .attr("text-anchor", "middle")
      .each(function (item) {
        const titleCenterY =
          item.category === "terminal"
            ? item.height * 0.62
            : item.height * (item.category === "decide" ? 0.58 : 0.61)
        const firstLineY =
          titleCenterY - ((item.titleLines.length - 1) * TITLE_LINE_HEIGHT) / 2
        d3.select(this)
          .selectAll("tspan")
          .data(item.titleLines)
          .join("tspan")
          .attr("x", item.width / 2)
          .attr("y", (_, index) => firstLineY + index * TITLE_LINE_HEIGHT)
          .text((line) => line)
      })
    node
      .append("title")
      .text((item) =>
        item.category === "terminal"
          ? `${item.title}\n${item.terminalDescription}\nTerminal outcome from ${item.selectNodeId}`
          : `${item.title}\n${item.id}`
      )

    const zoom = d3
      .zoom<SVGSVGElement, unknown>()
      .scaleExtent([nodeStatuses ? 0.15 : 0.35, 2.2])
      .on("zoom", (event) => {
        transformRef.current = event.transform
        root.attr("transform", event.transform.toString())
      })
    // Node selection must not trigger D3 double-click zoom.
    svg.call(zoom).on("dblclick.zoom", null)

    const graphKey = `${graph.graph_metadata.graph_id}:${graph.graph_metadata.graph_version}`
    const focusKey = focusNodeIds?.join("|") ?? ""
    const focusChanged = focusKeyRef.current !== focusKey
    const graphChanged =
      graphIdRef.current !== graphKey || (focusChanged && !focusKey)
    const widthChanged = canvasWidthRef.current !== size.width
    const focusedNodes = nodes.filter((node) => focusNodeIds?.includes(node.id))
    if (focusedNodes.length && (focusChanged || widthChanged || graphChanged)) {
      const left = Math.min(
        ...focusedNodes.map((node) => node.x - node.width / 2)
      )
      const right = Math.max(
        ...focusedNodes.map((node) => node.x + node.width / 2)
      )
      const top = Math.min(
        ...focusedNodes.map((node) => node.y - node.height / 2)
      )
      const bottom = Math.max(
        ...focusedNodes.map((node) => node.y + node.height / 2)
      )
      const scale = Math.min(
        1,
        (size.width * 0.86) / (right - left),
        Math.max(80, size.height - 180) / (bottom - top)
      )
      const x = size.width / 2 - (scale * (left + right)) / 2
      const y =
        Math.max(112, (size.height - scale * (bottom - top)) / 2) - scale * top
      const transform = d3.zoomIdentity.translate(x, y).scale(scale)
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches)
        svg.call(zoom.transform, transform)
      else svg.transition().duration(450).call(zoom.transform, transform)
    } else if (graphChanged || widthChanged) {
      const bounds = root.node()?.getBBox()
      if (bounds) {
        const scale = graphChanged
          ? Math.min(1, (size.width * 0.88) / bounds.width)
          : transformRef.current.k
        const x = size.width / 2 - scale * (bounds.x + bounds.width / 2)
        const y = graphChanged
          ? (nodeStatuses ? 112 : GRAPH_TOP_OFFSET) - scale * bounds.y
          : transformRef.current.y
        svg.call(zoom.transform, d3.zoomIdentity.translate(x, y).scale(scale))
      }
    } else {
      svg.call(zoom.transform, transformRef.current)
    }
    graphIdRef.current = graphKey
    canvasWidthRef.current = size.width
    focusKeyRef.current = focusKey

    return () => {
      svg.on(".zoom", null)
    }
  }, [
    execution,
    graph,
    onSelectNode,
    selectedNodeId,
    size,
    nodeStatuses,
    focusNodeIds,
  ])

  return (
    <div
      ref={containerRef}
      className="graph-canvas"
      aria-label="Policy execution graph"
    >
      <svg ref={svgRef} width="100%" height="100%" />
    </div>
  )
}
