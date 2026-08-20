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
  title: string
  titleLines: string[]
  category: string
  x: number
  y: number
  height: number
  status: string
  terminal?: boolean
}

type Edge = {
  id: string
  source: string
  target: string
  branchKey?: string
  condition?: string
  sourceIndex: number
  sourceCount: number
  targetIndex: number
  targetCount: number
  terminal?: boolean
}

const NODE_WIDTH = 190
const NODE_HALF_WIDTH = NODE_WIDTH / 2
const NODE_HORIZONTAL_GAP = 230
const NODE_VERTICAL_GAP = 56
const TITLE_LINE_HEIGHT = 17
const GRAPH_TOP_OFFSET = 76

function graphEdges(graph: GraphDocument): Edge[] {
  const edges: Edge[] = []
  const addEdge = (
    source: string,
    target: string,
    branchKey?: string,
    condition?: string,
  ) => {
    edges.push({
      id: `${source}\u0000${branchKey ?? target}\u0000${edges.length}`,
      source,
      target,
      branchKey,
      condition,
      sourceIndex: 0,
      sourceCount: 1,
      targetIndex: 0,
      targetCount: 1,
      terminal: target.startsWith("terminal:"),
    })
  }
  Object.entries(graph.nodes).forEach(([source, node]) => {
    node.next?.forEach((target) => addEdge(source, target))
    Object.entries(node.branches ?? {}).forEach(([branchKey, branch]) => {
      if (branch.next.length === 0) {
        addEdge(
          source,
          `terminal:${source}:${branchKey}`,
          branchKey,
          branch.description,
        )
        return
      }
      branch.next.forEach((target) =>
        addEdge(source, target, branchKey, branch.description),
      )
    })
  })

  const bySource = d3.group(edges, (edge) => edge.source)
  bySource.forEach((outgoing) => {
    outgoing.forEach((edge, index) => {
      edge.sourceIndex = index
      edge.sourceCount = outgoing.length
    })
  })
  const byTarget = d3.group(edges, (edge) => edge.target)
  byTarget.forEach((incoming) => {
    incoming.forEach((edge, index) => {
      edge.targetIndex = index
      edge.targetCount = incoming.length
    })
  })
  return edges
}

function graphLayers(graph: GraphDocument, edges: Edge[]): string[][] {
  const ids = [
    ...Object.keys(graph.nodes),
    ...edges.filter((edge) => edge.terminal).map((edge) => edge.target),
  ]
  const incoming = new Map(ids.map((id) => [id, 0]))
  const targets = new Map(ids.map((id) => [id, [] as string[]]))
  const depth = new Map(ids.map((id) => [id, 0]))

  edges.forEach(({ source, target }) => {
    incoming.set(target, (incoming.get(target) ?? 0) + 1)
    targets.get(source)?.push(target)
  })

  const queue = ids.filter((id) => incoming.get(id) === 0)
  const processed = new Set<string>()
  while (queue.length) {
    const id = queue.shift()!
    processed.add(id)
    targets.get(id)?.forEach((target) => {
      depth.set(target, Math.max(depth.get(target) ?? 0, (depth.get(id) ?? 0) + 1))
      incoming.set(target, (incoming.get(target) ?? 1) - 1)
      if (incoming.get(target) === 0) queue.push(target)
    })
  }

  let finalDepth = Math.max(0, ...depth.values())
  ids.filter((id) => !processed.has(id)).forEach((id) => {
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

function wrapTitle(value: string, maxCharacters: number) {
  return value.trim().split(/\s+/).reduce((lines, word) => {
    const current = lines.at(-1)
    if (!current || `${current} ${word}`.length > maxCharacters) {
      lines.push(word)
    } else {
      lines[lines.length - 1] = `${current} ${word}`
    }
    return lines
  }, [] as string[])
}

function branchLabelLines(edge: Edge) {
  return wrapTitle(`${edge.branchKey}: ${edge.condition}`, 28)
}

function nodeHeight(category: string, lineCount: number) {
  const baseHeight = category === "decide" ? 112 : 82
  return baseHeight + Math.max(0, lineCount - 2) * TITLE_LINE_HEIGHT
}

function nodePath(category: string, height: number) {
  if (category === "decide") {
    return `M${NODE_HALF_WIDTH},0 L${NODE_WIDTH},${height / 2} L${NODE_HALF_WIDTH},${height} L0,${height / 2} Z`
  }
  if (category === "observe") {
    return `M12,0 H174 L${NODE_WIDTH},16 V${height - 12} Q${NODE_WIDTH},${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
  }
  return `M12,0 H178 Q${NODE_WIDTH},0 ${NODE_WIDTH},12 V${height - 12} Q${NODE_WIDTH},${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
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

    const edges = graphEdges(graph)
    const layers = graphLayers(graph, edges)
    const history = new Map(execution.history.map((entry) => [entry.node_id, entry.status]))
    const centerX = Math.max(size.width / 2, 470)
    const nodeRows = layers.map((layer) =>
      layer.map((id) => {
        const graphNode = graph.nodes[id]
        const terminal = id.startsWith("terminal:")
        const category = terminal ? "terminal" : graphNode.category
        const title = terminal ? "End" : graphNode.title
        const titleLines = wrapTitle(title, category === "decide" ? 17 : 25)
        return {
          id,
          title,
          titleLines,
          category,
          x: 0,
          y: 0,
          height: nodeHeight(category, titleLines.length),
          status:
            terminal
              ? "terminal"
              : execution.current_node_id === id
                ? "running"
                : history.get(id) ?? "pending",
          terminal,
        }
      })
    )
    let nextLayerTop = 0
    const nodes: PositionedNode[] = nodeRows.flatMap((layer) => {
      const layerHeight = Math.max(...layer.map((item) => item.height))
      const layerCenterY = nextLayerTop + layerHeight / 2
      nextLayerTop += layerHeight + NODE_VERTICAL_GAP
      return layer.map((item, index) => ({
        ...item,
        x: centerX + (index - (layer.length - 1) / 2) * NODE_HORIZONTAL_GAP,
        y: layerCenterY,
      }))
    })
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

    root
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
      .attr("d", (edge) => {
        const source = positions.get(edge.source)!
        const target = positions.get(edge.target)!
        const sourceOffset =
          (edge.sourceIndex - (edge.sourceCount - 1) / 2) * 24
        const targetOffset =
          (edge.targetIndex - (edge.targetCount - 1) / 2) * 24
        const startX = source.x + sourceOffset
        const startY = source.y + source.height / 2
        const endX = target.x + targetOffset
        const endY = target.y - target.height / 2
        const middleY = startY + (endY - startY) / 2
        return `M${startX},${startY} C${startX},${middleY} ${endX},${middleY} ${endX},${endY}`
      })
      .attr("marker-end", "url(#graph-arrow)")

    const edgeLabels = root
      .append("g")
      .attr("class", "graph-edge-labels")
      .selectAll<SVGGElement, Edge>("g")
      .data(edges.filter((edge) => edge.branchKey))
      .join("g")
      .attr("transform", (edge) => {
        const source = positions.get(edge.source)!
        const target = positions.get(edge.target)!
        const sourceOffset =
          (edge.sourceIndex - (edge.sourceCount - 1) / 2) * 24
        const targetOffset =
          (edge.targetIndex - (edge.targetCount - 1) / 2) * 24
        const labelX = (source.x + sourceOffset + target.x + targetOffset) / 2
        const labelY =
          (source.y + source.height / 2 + target.y - target.height / 2) / 2
        return `translate(${labelX},${labelY})`
      })

    edgeLabels
      .append("rect")
      .attr("class", "graph-edge-label-background")
      .attr("x", -86)
      .attr("y", (edge) => -(branchLabelLines(edge).length * 12 + 8) / 2)
      .attr("width", 172)
      .attr("height", (edge) => branchLabelLines(edge).length * 12 + 8)
      .attr("rx", 5)
    edgeLabels
      .append("text")
      .attr("class", "graph-edge-label")
      .attr("text-anchor", "middle")
      .each(function (edge) {
        const lines = branchLabelLines(edge)
        d3.select(this)
          .selectAll("tspan")
          .data(lines)
          .join("tspan")
          .attr("x", 0)
          .attr("y", (_, index) =>
            index * 12 - ((lines.length - 1) * 12) / 2 + 3,
          )
          .text((line) => line)
      })

    const node = root
      .append("g")
      .attr("class", "graph-nodes")
      .selectAll<SVGGElement, PositionedNode>("g")
      .data(nodes)
      .join("g")
      .attr("class", (item) =>
        [
          "graph-node",
          `is-${item.status}`,
          item.id === selectedNodeId ? "is-selected" : "",
        ].join(" ")
      )
      .attr("data-node-id", (item) => item.id)
      .attr("role", (item) => (item.terminal ? "img" : "button"))
      .attr("tabindex", (item) => (item.terminal ? null : 0))
      .attr("aria-label", (item) => `${item.title}, ${item.status}`)
      .attr("transform", (item) =>
        `translate(${item.x - NODE_HALF_WIDTH},${item.y - item.height / 2})`
      )
      .on("click", (_, item) => {
        if (!item.terminal) onSelectNode(item.id)
      })
      .on("keydown", (event: KeyboardEvent, item) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault()
          if (!item.terminal) onSelectNode(item.id)
        }
      })

    node
      .append("path")
      .attr("class", (item) => `graph-node-shape is-${item.category}`)
      .attr("d", (item) => nodePath(item.category, item.height))
    node
      .append("circle")
      .attr("class", "graph-node-signal")
      .attr("cx", (item) => (item.category === "decide" ? 68 : 18))
      .attr("cy", (item) => (item.category === "decide" ? 30 : 19))
      .attr("r", 3)
    node
      .append("text")
      .attr("class", "graph-node-category")
      .attr("x", (item) => (item.category === "decide" ? 78 : 28))
      .attr("y", (item) => (item.category === "decide" ? 33 : 22))
      .text((item) => item.category)
    node
      .append("text")
      .attr("class", "graph-node-title")
      .attr("x", (item) => (item.category === "decide" ? NODE_HALF_WIDTH : 16))
      .attr("text-anchor", (item) => (item.category === "decide" ? "middle" : "start"))
      .each(function (item) {
        const titleCenterY = item.height * (item.category === "decide" ? 0.62 : 0.64)
        const firstLineY =
          titleCenterY - ((item.titleLines.length - 1) * TITLE_LINE_HEIGHT) / 2
        d3.select(this)
          .selectAll("tspan")
          .data(item.titleLines)
          .join("tspan")
          .attr("x", item.category === "decide" ? NODE_HALF_WIDTH : 16)
          .attr("y", (_, index) => firstLineY + index * TITLE_LINE_HEIGHT)
          .text((line) => line)
      })
    node.append("title").text((item) => `${item.title}\n${item.id}`)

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
        const scale = Math.min(1, (size.width * 0.72) / bounds.width)
        const x = size.width / 2 - scale * (bounds.x + bounds.width / 2)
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
    <div ref={containerRef} className="graph-canvas" aria-label="Policy execution graph">
      <svg ref={svgRef} width="100%" height="100%" />
    </div>
  )
}
