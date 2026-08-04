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
  category: string
  x: number
  y: number
  height: number
  status: string
}

type Edge = { source: string; target: string }

function graphEdges(graph: GraphDocument): Edge[] {
  const edges = new Map<string, Edge>()
  const addEdge = (source: string, target: string) => {
    edges.set(`${source}\u0000${target}`, { source, target })
  }
  Object.entries(graph.nodes).forEach(([source, node]) => {
    node.next?.forEach((target) => addEdge(source, target))
    Object.values(node.branches ?? {}).forEach((branch) => {
      branch.next.forEach((target) => addEdge(source, target))
    })
  })
  return [...edges.values()]
}

function graphLayers(graph: GraphDocument, edges: Edge[]): string[][] {
  const ids = Object.keys(graph.nodes)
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

function nodeHeight(category: string) {
  return category === "decide" ? 88 : 72
}

function nodePath(category: string, height: number) {
  if (category === "decide") {
    return `M95,0 L190,${height / 2} L95,${height} L0,${height / 2} Z`
  }
  if (category === "observe") {
    return `M12,0 H174 L190,16 V${height - 12} Q190,${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
  }
  return `M12,0 H178 Q190,0 190,12 V${height - 12} Q190,${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
}

function truncate(value: string, length: number) {
  return value.length > length ? `${value.slice(0, length - 1)}…` : value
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
  const [size, setSize] = useState({ width: 1200, height: 800 })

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
    if (!svgRef.current) return
    const svg = d3.select(svgRef.current)
    svg.selectAll("*").remove()

    const edges = graphEdges(graph)
    const layers = graphLayers(graph, edges)
    const history = new Map(execution.history.map((entry) => [entry.node_id, entry.status]))
    const centerX = Math.max(size.width / 2, 470)
    const nodes: PositionedNode[] = layers.flatMap((layer, depth) =>
      layer.map((id, index) => {
        const category = graph.nodes[id].category
        return {
          id,
          title: graph.nodes[id].title,
          category,
          x: centerX + (index - (layer.length - 1) / 2) * 230,
          y: 100 + depth * 140,
          height: nodeHeight(category),
          status:
            execution.current_node_id === id ? "running" : history.get(id) ?? "pending",
        }
      })
    )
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
        const startX = source.x
        const startY = source.y + source.height / 2
        const endX = target.x
        const endY = target.y - target.height / 2
        const middleY = startY + (endY - startY) / 2
        return `M${startX},${startY} C${startX},${middleY} ${endX},${middleY} ${endX},${endY}`
      })
      .attr("marker-end", "url(#graph-arrow)")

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
      .attr("role", "button")
      .attr("tabindex", 0)
      .attr("aria-label", (item) => `${item.title}, ${item.status}`)
      .attr("transform", (item) => `translate(${item.x - 95},${item.y - item.height / 2})`)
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
      .attr("d", (item) => nodePath(item.category, item.height))
    node
      .append("circle")
      .attr("class", "graph-node-signal")
      .attr("cx", (item) => (item.category === "decide" ? 95 : 18))
      .attr("cy", (item) => (item.category === "decide" ? 13 : 18))
      .attr("r", 4)
    node
      .append("text")
      .attr("class", "graph-node-category")
      .attr("x", (item) => (item.category === "decide" ? 95 : 30))
      .attr("y", (item) => (item.category === "decide" ? 32 : 21))
      .attr("text-anchor", (item) => (item.category === "decide" ? "middle" : "start"))
      .text((item) => `${item.category} · ${item.status}`)
    node
      .append("text")
      .attr("class", "graph-node-title")
      .attr("x", (item) => (item.category === "decide" ? 95 : 16))
      .attr("y", (item) => (item.category === "decide" ? 59 : 47))
      .attr("text-anchor", (item) => (item.category === "decide" ? "middle" : "start"))
      .text((item) => truncate(item.title, 28))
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
        const y = 56 - scale * bounds.y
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
