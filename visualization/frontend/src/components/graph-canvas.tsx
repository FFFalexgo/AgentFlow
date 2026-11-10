import { useEffect, useRef, useState } from "react"
import * as d3 from "d3"

import type { ExecutionSnapshot, GraphDocument } from "@/types"

type GraphCanvasProps = {
  graph: GraphDocument
  execution: ExecutionSnapshot
  selectedNodeId: string | null
  onSelectNode: (nodeId: string) => void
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
type Point = { x: number; y: number }
type Bounds = { left: number; right: number; top: number; bottom: number }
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
const TITLE_LINE_HEIGHT = 15
const GRAPH_TOP_OFFSET = 76
const GRAPH_CONTROL_GUTTER = 340
const EDGE_NODE_PADDING = 14
const EDGE_PORT_OFFSET = 24
const EDGE_LANE_MARGIN = 22
const EDGE_LANE_SEPARATION = 10
const EDGE_CORNER_RADIUS = 10

function terminalNodeId(source: string, outcome: string) {
  return `terminal:${source}:${outcome}`
}

function graphData(graph: GraphDocument) {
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

function nodeBounds(node: PositionedNode, padding = 0): Bounds {
  return {
    left: node.x - node.width / 2 - padding,
    right: node.x + node.width / 2 + padding,
    top: node.y - node.height / 2 - padding,
    bottom: node.y + node.height / 2 + padding,
  }
}

function pointInsideBounds(point: Point, bounds: Bounds) {
  return (
    point.x >= bounds.left &&
    point.x <= bounds.right &&
    point.y >= bounds.top &&
    point.y <= bounds.bottom
  )
}

function segmentIntersectsBounds(start: Point, end: Point, bounds: Bounds) {
  if (start.x === end.x) {
    return (
      start.x >= bounds.left &&
      start.x <= bounds.right &&
      Math.max(start.y, end.y) >= bounds.top &&
      Math.min(start.y, end.y) <= bounds.bottom
    )
  }
  if (start.y === end.y) {
    return (
      start.y >= bounds.top &&
      start.y <= bounds.bottom &&
      Math.max(start.x, end.x) >= bounds.left &&
      Math.min(start.x, end.x) <= bounds.right
    )
  }
  return false
}

function directCurveIntersectsNodes(
  start: Point,
  end: Point,
  obstacles: Bounds[]
) {
  const middleY = start.y + (end.y - start.y) / 2
  for (let step = 0; step <= 40; step += 1) {
    const time = step / 40
    const inverse = 1 - time
    const point = {
      x:
        inverse ** 3 * start.x +
        3 * inverse ** 2 * time * start.x +
        3 * inverse * time ** 2 * end.x +
        time ** 3 * end.x,
      y:
        inverse ** 3 * start.y +
        3 * inverse ** 2 * time * middleY +
        3 * inverse * time ** 2 * middleY +
        time ** 3 * end.y,
    }
    if (obstacles.some((bounds) => pointInsideBounds(point, bounds))) {
      return true
    }
  }
  return false
}

function routeIsClear(points: Point[], obstacles: Bounds[]) {
  return points.slice(1).every((point, index) =>
    obstacles.every(
      (bounds) =>
        !segmentIntersectsBounds(points[index], point, bounds)
    )
  )
}

function compactPoints(points: Point[]) {
  return points.filter(
    (point, index) =>
      index === 0 ||
      point.x !== points[index - 1].x ||
      point.y !== points[index - 1].y
  )
}

function roundedOrthogonalPath(input: Point[]) {
  const points = compactPoints(input)
  if (points.length < 2) return ""
  let path = `M${points[0].x},${points[0].y}`

  for (let index = 1; index < points.length - 1; index += 1) {
    const previous = points[index - 1]
    const corner = points[index]
    const next = points[index + 1]
    const incoming = Math.hypot(corner.x - previous.x, corner.y - previous.y)
    const outgoing = Math.hypot(next.x - corner.x, next.y - corner.y)
    const radius = Math.min(
      EDGE_CORNER_RADIUS,
      incoming / 2,
      outgoing / 2
    )
    const before = {
      x: corner.x + ((previous.x - corner.x) / incoming) * radius,
      y: corner.y + ((previous.y - corner.y) / incoming) * radius,
    }
    const after = {
      x: corner.x + ((next.x - corner.x) / outgoing) * radius,
      y: corner.y + ((next.y - corner.y) / outgoing) * radius,
    }
    path += ` L${before.x},${before.y} Q${corner.x},${corner.y} ${after.x},${after.y}`
  }

  const end = points.at(-1)!
  return `${path} L${end.x},${end.y}`
}

function edgePath(
  edge: Edge,
  edgeIndex: number,
  positions: Map<string, PositionedNode>,
  nodes: PositionedNode[]
) {
  const source = positions.get(edge.source)!
  const target = positions.get(edge.target)!
  const start = { x: source.x, y: source.y + source.height / 2 }
  const end = { x: target.x, y: target.y - target.height / 2 }
  const obstacles = nodes
    .filter((node) => node.id !== source.id && node.id !== target.id)
    .map((node) => nodeBounds(node, EDGE_NODE_PADDING))
  const middleY = start.y + (end.y - start.y) / 2

  if (!directCurveIntersectsNodes(start, end, obstacles)) {
    return `M${start.x},${start.y} C${start.x},${middleY} ${end.x},${middleY} ${end.x},${end.y}`
  }

  const availableHeight = end.y - start.y
  const portOffset = Math.min(
    EDGE_PORT_OFFSET,
    Math.max(8, availableHeight / 3)
  )
  const exitY = start.y + portOffset
  const approachY = end.y - portOffset
  const verticalObstacles = obstacles.filter(
    (bounds) => bounds.bottom >= exitY && bounds.top <= approachY
  )
  const outerLeft = Math.min(
    start.x,
    end.x,
    ...verticalObstacles.map((bounds) => bounds.left)
  )
  const outerRight = Math.max(
    start.x,
    end.x,
    ...verticalObstacles.map((bounds) => bounds.right)
  )
  const laneBases = [
    ...verticalObstacles.flatMap((bounds) => [
      bounds.left - EDGE_LANE_MARGIN,
      bounds.right + EDGE_LANE_MARGIN,
    ]),
    outerLeft - EDGE_LANE_MARGIN,
    outerRight + EDGE_LANE_MARGIN,
  ]
  const laneOffsets = [0, -1, 1, -2, 2].map(
    (offset) => offset * EDGE_LANE_SEPARATION
  )
  const candidates = [...new Set(laneBases.flatMap((lane) =>
    laneOffsets.map((offset) => lane + offset)
  ))].sort((left, right) => {
    const leftScore = Math.abs(left - start.x) + Math.abs(left - end.x)
    const rightScore = Math.abs(right - start.x) + Math.abs(right - end.x)
    if (leftScore !== rightScore) return leftScore - rightScore
    return (edgeIndex % 2 === 0 ? left - right : right - left)
  })

  for (const laneX of candidates) {
    const points = [
      start,
      { x: start.x, y: exitY },
      { x: laneX, y: exitY },
      { x: laneX, y: approachY },
      { x: end.x, y: approachY },
      end,
    ]
    if (routeIsClear(points, obstacles)) {
      return roundedOrthogonalPath(points)
    }
  }

  const fallbackX =
    outerRight + EDGE_LANE_MARGIN + (edgeIndex % 5) * EDGE_LANE_SEPARATION
  return roundedOrthogonalPath([
    start,
    { x: start.x, y: exitY },
    { x: fallbackX, y: exitY },
    { x: fallbackX, y: approachY },
    { x: end.x, y: approachY },
    end,
  ])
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
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const transformRef = useRef(d3.zoomIdentity)
  const graphIdRef = useRef("")
  const [size, setSize] = useState({ width: 0, height: 0 })

  useEffect(() => {
    if (!containerRef.current) return
    const observer = new ResizeObserver(([entry]) => {
      setSize({
        width: Math.max(entry.contentRect.width, 320),
        height: Math.max(entry.contentRect.height, 480),
      })
    })
    observer.observe(containerRef.current)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!svgRef.current || !size.width || !size.height) return
    const svg = d3.select(svgRef.current)
    svg.selectAll("*").remove()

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
              sourceEntry.result?.decision === terminal.outcome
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
          category === "decide" ? 17 : category === "observe" ? 18 : 20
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
            execution.current_node_id === id
              ? "running"
              : (history.get(id) ?? "pending"),
        }
      })
    )
    const nodes = positionNodes(nodeRows, edges)
    const positions = new Map(nodes.map((node) => [node.id, node]))
    const root = svg.append("g")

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
        if (targetStatus === "running") return "is-active"
        if (sourceStatus === "completed" && targetStatus === "completed") {
          return "is-completed"
        }
        return null
      })
      .attr("d", (edge, index) => edgePath(edge, index, positions, nodes))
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
      .on("click", (_, item) => onSelectNode(item.id))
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
      .scaleExtent([0.35, 2.2])
      .on("zoom", (event) => {
        transformRef.current = event.transform
        root.attr("transform", event.transform.toString())
      })
    svg.call(zoom)

    const graphKey = `${graph.graph_metadata.graph_id}:${graph.graph_metadata.graph_version}`
    if (graphIdRef.current !== graphKey) {
      graphIdRef.current = graphKey
      const bounds = root.node()?.getBBox()
      if (bounds) {
        const leftGutter = size.width >= 900 ? GRAPH_CONTROL_GUTTER : 0
        const availableWidth = size.width - leftGutter
        const scale = Math.min(1, (availableWidth * 0.88) / bounds.width)
        const x =
          leftGutter +
          availableWidth / 2 -
          scale * (bounds.x + bounds.width / 2)
        const y = GRAPH_TOP_OFFSET - scale * bounds.y
        svg.call(zoom.transform, d3.zoomIdentity.translate(x, y).scale(scale))
      }
    } else {
      svg.call(zoom.transform, transformRef.current)
    }

    return () => {
      svg.on(".zoom", null)
    }
  }, [execution, graph, onSelectNode, selectedNodeId, size])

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
