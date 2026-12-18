"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CloseOutlined,
  ExpandAltOutlined,
  ShrinkOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Flex,
  Space,
  Spin,
  Switch,
  Tag,
  Tree,
  Typography,
  type DescriptionsProps,
  type TreeDataNode,
} from "antd";

import { getTraceDetail, type TraceDetail, type TraceSpan } from "@/lib/api";
import {
  formatDateTime,
  formatDuration,
  formatNodeTokens,
  formatNumber,
  nodeAccent,
  nodeTypeLabel,
  outcomeColor,
  outcomeLabel,
} from "@/lib/format";
import { maskSensitive } from "@/lib/redact";

const { Text } = Typography;

interface SpanTreeNode extends TreeDataNode {
  key: string;
  span: TraceSpan;
  children?: SpanTreeNode[];
}

interface SpanNode {
  span: TraceSpan;
  children: SpanNode[];
}

function compareSpan(a: TraceSpan, b: TraceSpan): number {
  const left = new Date(a.start_time).getTime();
  const right = new Date(b.start_time).getTime();
  if (!Number.isNaN(left) && !Number.isNaN(right) && left !== right) {
    return left - right;
  }
  return a.span_id.localeCompare(b.span_id);
}

function buildSpanTree(spans: TraceSpan[]): SpanNode[] {
  const sorted = [...spans].sort(compareSpan);
  const nodes = new Map<string, SpanNode>();
  for (const span of sorted) {
    nodes.set(span.span_id, { span, children: [] });
  }
  const roots: SpanNode[] = [];
  for (const span of sorted) {
    const node = nodes.get(span.span_id)!;
    const parent = span.parent_span_id
      ? nodes.get(span.parent_span_id)
      : undefined;
    // 父节点缺失或自引用时直接作为根节点渲染，避免节点丢失
    if (parent && parent !== node) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  }
  return roots;
}

function toTreeData(nodes: SpanNode[]): SpanTreeNode[] {
  return nodes.map((node) => ({
    key: node.span.span_id,
    span: node.span,
    children: node.children.length > 0 ? toTreeData(node.children) : undefined,
  }));
}

function collectExpandableKeys(nodes: SpanNode[], out: string[] = []): string[] {
  for (const node of nodes) {
    if (node.children.length > 0) {
      out.push(node.span.span_id);
      collectExpandableKeys(node.children, out);
    }
  }
  return out;
}

interface TraceDrawerProps {
  traceId: string | null;
  onClose: () => void;
}

export function TraceDrawer({ traceId, onClose }: TraceDrawerProps) {
  return (
    <Drawer
      open={Boolean(traceId)}
      onClose={onClose}
      width={760}
      rootClassName="trace-drawer"
      title={
        <div className="drawer-title">
          <span className="title">调用链详情</span>
          <span className="subtitle" title={traceId ?? ""}>
            {traceId}
          </span>
        </div>
      }
    >
      {traceId ? <TraceDrawerContent key={traceId} traceId={traceId} /> : null}
    </Drawer>
  );
}

function TraceDrawerContent({ traceId }: { traceId: string }) {
  const [detail, setDetail] = useState<TraceDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [masked, setMasked] = useState(true);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getTraceDetail(traceId)
      .then((data) => {
        if (cancelled) return;
        setDetail(data);
        setExpanded(new Set(collectExpandableKeys(buildSpanTree(data.spans))));
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "加载调用链失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [traceId, reloadTick]);

  const treeData = useMemo<SpanTreeNode[]>(() => {
    if (!detail) return [];
    return toTreeData(buildSpanTree(detail.spans));
  }, [detail]);

  const selectedSpan = useMemo(() => {
    if (!detail || !selectedId) return null;
    return detail.spans.find((span) => span.span_id === selectedId) ?? null;
  }, [detail, selectedId]);

  const expandAll = useCallback(() => {
    if (detail) {
      setExpanded(new Set(collectExpandableKeys(buildSpanTree(detail.spans))));
    }
  }, [detail]);

  const collapseAll = useCallback(() => {
    setExpanded(new Set());
  }, []);

  if (loading) {
    return (
      <div
        className="trace-drawer-scroll"
        style={{ alignItems: "center", justifyContent: "center" }}
      >
        <Spin tip="正在加载调用链…">
          <div style={{ width: 220, height: 60 }} />
        </Spin>
      </div>
    );
  }

  if (error) {
    return (
      <div className="trace-drawer-scroll">
        <Alert
          type="error"
          showIcon
          message="加载调用链失败"
          description={error}
          action={
            <Button
              size="small"
              onClick={() => setReloadTick((tick) => tick + 1)}
            >
              重试
            </Button>
          }
        />
      </div>
    );
  }

  if (!detail) return null;

  const displayText = (text: string | null | undefined): string =>
    masked ? maskSensitive(text ?? "") : text ?? "";

  const summaryItems: DescriptionsProps["items"] = [
    {
      key: "info_type",
      label: "信息类型",
      children: (
        <Tag color="blue" bordered={false} style={{ marginInlineEnd: 0 }}>
          {detail.info_type || "—"}
        </Tag>
      ),
    },
    {
      key: "request_time",
      label: "请求时间",
      children: (
        <Text className="mono-text" style={{ fontSize: 12 }}>
          {formatDateTime(detail.request_time)}
        </Text>
      ),
    },
    {
      key: "outcome",
      label: "执行结果",
      children: (
        <Space size={8} wrap>
          <Tag
            color={outcomeColor(detail.outcome)}
            bordered={false}
            style={{ marginInlineEnd: 0 }}
          >
            {outcomeLabel(detail.outcome)}
          </Tag>
          <Text className="mono-text" style={{ fontSize: 12 }}>
            耗时 {formatDuration(detail.duration_ms)}
          </Text>
          {detail.retry_count > 0 && (
            <Tag color="warning" bordered={false} style={{ marginInlineEnd: 0 }}>
              重试 {detail.retry_count} 次
            </Tag>
          )}
        </Space>
      ),
    },
    {
      key: "usage",
      label: "Token",
      children: (
        <Space size={12} wrap>
          <span className="mono-text" style={{ fontSize: 12 }}>
            总计 {formatNumber(detail.total_tokens)}
          </span>
          <Text type="secondary" style={{ fontSize: 12 }}>
            输入 {formatNumber(detail.input_tokens)} / 输出{" "}
            {formatNumber(detail.output_tokens)}
          </Text>
        </Space>
      ),
    },
    {
      key: "models",
      label: "模型",
      children: <span style={{ fontSize: 13 }}>{detail.models.join("、") || "—"}</span>,
    },
    {
      key: "tools",
      label: "工具",
      children: <span style={{ fontSize: 13 }}>{detail.tools.join("、") || "—"}</span>,
    },
    ...(detail.error_summary
      ? [
          {
            key: "error",
            label: "失败原因",
            children: (
              <Text type="danger" style={{ fontSize: 12 }}>
                {displayText(detail.error_summary)}
              </Text>
            ),
          },
        ]
      : []),
    {
      key: "query",
      label: "问题",
      children: (
        <span style={{ whiteSpace: "pre-wrap" }}>
          {detail.query ? displayText(detail.query) : "—"}
        </span>
      ),
    },
    {
      key: "answer",
      label: "回答",
      children: (
        <span className="summary-answer">
          {detail.answer ? displayText(detail.answer) : "—"}
        </span>
      ),
    },
  ];

  return (
    <>
      <div className="trace-drawer-scroll">
        <Flex align="center" justify="space-between" style={{ marginBottom: 4 }}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            已对手机号、邮箱、证件号、Token 等敏感信息脱敏
          </Text>
          <Space size={6}>
            <Text style={{ fontSize: 12 }}>脱敏显示</Text>
            <Switch
              size="small"
              checked={masked}
              onChange={setMasked}
              aria-label="脱敏显示"
            />
          </Space>
        </Flex>

        <Card
          size="small"
          className="summary-card"
          bordered={false}
          style={{ border: "1px solid var(--admin-border)" }}
        >
          <Descriptions
            column={1}
            size="small"
            colon={false}
            items={summaryItems}
          />
        </Card>

        <Card
          size="small"
          className="chain-card"
          title={
            <Space size={8}>
              <span style={{ fontWeight: 600 }}>调用链</span>
              <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
                {detail.spans.length} 个节点
              </Text>
            </Space>
          }
          extra={
            <Space size={0}>
              <Button
                type="text"
                size="small"
                icon={<ExpandAltOutlined />}
                onClick={expandAll}
              >
                全部展开
              </Button>
              <Button
                type="text"
                size="small"
                icon={<ShrinkOutlined />}
                onClick={collapseAll}
              >
                全部收起
              </Button>
            </Space>
          }
        >
          {treeData.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="该 trace 暂无 span 数据"
              style={{ padding: "24px 0" }}
            />
          ) : (
            <Tree<SpanTreeNode>
              className="trace-tree"
              blockNode
              showLine={{ showLeafIcon: false }}
              treeData={treeData}
              expandedKeys={[...expanded]}
              onExpand={(keys) =>
                setExpanded(new Set(keys.map((key) => String(key))))
              }
              selectedKeys={selectedId ? [selectedId] : []}
              onSelect={(keys) => {
                setSelectedId(keys.length > 0 ? String(keys[0]) : null);
              }}
              titleRender={(node) => <SpanNodeTitle span={node.span} />}
            />
          )}
        </Card>
      </div>

      {selectedSpan && (
        <SpanDetailFloat
          span={selectedSpan}
          masked={masked}
          onClose={() => setSelectedId(null)}
        />
      )}
    </>
  );
}

function SpanNodeTitle({ span }: { span: TraceSpan }) {
  const attributes = span.attributes ?? {};
  const model =
    typeof attributes["llm.model"] === "string"
      ? (attributes["llm.model"] as string)
      : "";
  const tool =
    typeof attributes["tool.name"] === "string"
      ? (attributes["tool.name"] as string)
      : "";
  const detail = span.name === "llm.call" ? model : span.name === "tool.call" ? tool : "";
  const isError = span.status_code === "ERROR";
  const retryCount =
    typeof attributes["llm.retry_count"] === "number"
      ? (attributes["llm.retry_count"] as number)
      : 0;
  const isToolRetry = attributes["tool.is_retry"] === true;
  const toolAttempt =
    typeof attributes["tool.attempt"] === "number"
      ? (attributes["tool.attempt"] as number)
      : 2;

  return (
    <div className="span-node">
      <div className="span-node-main">
        <span
          className="span-node-dot"
          style={{ backgroundColor: nodeAccent(span.name) }}
        />
        <span className="span-node-label">
          {nodeTypeLabel(span.name)}
          {detail ? ` · ${detail}` : ""}
        </span>
        {isError && (
          <Tag color="error" bordered={false} style={{ marginInlineEnd: 0 }}>
            失败
          </Tag>
        )}
        {retryCount > 0 && (
          <Tag color="warning" bordered={false} style={{ marginInlineEnd: 0 }}>
            重试 {retryCount}
          </Tag>
        )}
        {isToolRetry && (
          <Tag color="warning" bordered={false} style={{ marginInlineEnd: 0 }}>
            重试第 {toolAttempt} 次
          </Tag>
        )}
      </div>
      <div className="span-node-meta">
        <span>{formatDuration(span.duration_ms)}</span>
        <span className="span-node-tokens">{formatNodeTokens(span)}</span>
      </div>
    </div>
  );
}

function formatRawOutput(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

function SpanDetailFloat({
  span,
  masked,
  onClose,
}: {
  span: TraceSpan;
  masked: boolean;
  onClose: () => void;
}) {
  const attributes = span.attributes ?? {};
  const hasAttributes = Object.keys(attributes).length > 0;
  const isError = span.status_code === "ERROR";
  const displayText = (text: string): string =>
    masked ? maskSensitive(text) : text;
  const errorMessage =
    (typeof attributes["error.message"] === "string"
      ? attributes["error.message"]
      : "") ||
    span.status_message ||
    (typeof attributes["error.type"] === "string" ? attributes["error.type"] : "");
  const llmRetryCount =
    typeof attributes["llm.retry_count"] === "number"
      ? (attributes["llm.retry_count"] as number)
      : 0;
  const llmRetryReasons =
    typeof attributes["llm.retry_reasons"] === "string"
      ? attributes["llm.retry_reasons"]
      : "";
  const toolRetryReason =
    typeof attributes["tool.retry_reason"] === "string"
      ? attributes["tool.retry_reason"]
      : "";

  const items: DescriptionsProps["items"] = [
    { key: "type", label: "节点类型", children: nodeTypeLabel(span.name) },
    {
      key: "span_name",
      label: "Span 名称",
      children: <span className="mono-text">{span.name}</span>,
    },
    {
      key: "span_id",
      label: "Span ID",
      children: (
        <Text
          className="mono-text"
          style={{ fontSize: 12 }}
          copyable={{ text: span.span_id, tooltips: ["复制", "已复制"] }}
        >
          {span.span_id}
        </Text>
      ),
    },
    {
      key: "parent_span_id",
      label: "父 Span ID",
      children: (
        <span className="mono-text">{span.parent_span_id || "—"}</span>
      ),
    },
    {
      key: "kind",
      label: "Span Kind",
      children: <span className="mono-text">{span.kind}</span>,
    },
    {
      key: "status",
      label: "状态",
      children: isError ? (
        <Text type="danger" style={{ fontSize: 12 }}>
          ERROR{span.status_message ? ` · ${span.status_message}` : ""}
        </Text>
      ) : (
        <Text type="success" style={{ fontSize: 12 }}>
          {span.status_code}
        </Text>
      ),
    },
    {
      key: "start",
      label: "开始时间",
      children: (
        <span className="mono-text">{formatDateTime(span.start_time)}</span>
      ),
    },
    {
      key: "end",
      label: "结束时间",
      children: <span className="mono-text">{formatDateTime(span.end_time)}</span>,
    },
    {
      key: "duration",
      label: "请求耗时",
      children: (
        <span className="mono-text">{formatDuration(span.duration_ms)}</span>
      ),
    },
  ];

  return (
    <aside className="span-detail-float" aria-label="节点详情">
      <div className="span-detail-float-header">
        <div>
          <div className="caption">节点详情</div>
          <div className="name">{nodeTypeLabel(span.name)}</div>
        </div>
        <Button
          type="text"
          size="small"
          icon={<CloseOutlined />}
          aria-label="关闭节点详情"
          onClick={onClose}
        />
      </div>

      <div className="span-detail-float-body">
        {isError && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 12 }}
            message="调用失败"
            description={
              errorMessage ? displayText(errorMessage) : "未记录失败原因"
            }
          />
        )}
        {llmRetryCount > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`模型调用重试 ${llmRetryCount} 次`}
            description={
              llmRetryReasons
                ? `重试原因：${displayText(llmRetryReasons)}`
                : "未记录重试原因"
            }
          />
        )}
        {toolRetryReason && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message="重复工具调用"
            description={
              toolRetryReason === "previous_call_failed"
                ? "上次调用失败后重试"
                : "参数相同的重复调用"
            }
          />
        )}

        <Descriptions column={1} size="small" colon={false} items={items} />

        <div className="token-panel">
          <div className="token-cell">
            <div className="token-value">{formatNumber(span.input_tokens)}</div>
            <div className="token-label">输入</div>
          </div>
          <div className="token-cell">
            <div className="token-value">{formatNumber(span.output_tokens)}</div>
            <div className="token-label">输出</div>
          </div>
          <div className="token-cell">
            <div className="token-value total">
              {formatNumber(span.total_tokens)}
            </div>
            <div className="token-label">总计</div>
          </div>
        </div>

        <div>
          <Flex align="center" justify="space-between" style={{ marginBottom: 6 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>输入</Text>
          </Flex>
          {span.input ? (
            <pre className="attributes-pre">{displayText(span.input)}</pre>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>
              无输入内容
            </Text>
          )}
        </div>

        <div>
          <Flex align="center" justify="space-between" style={{ marginBottom: 6 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>输出</Text>
          </Flex>
          {span.output ? (
            <pre className="attributes-pre">{displayText(span.output)}</pre>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>
              无输出内容
            </Text>
          )}
        </div>

        <div>
          <Flex align="center" justify="space-between" style={{ marginBottom: 6 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>原始输出</Text>
          </Flex>
          {span.raw_output ? (
            <pre className="attributes-pre">
              {displayText(formatRawOutput(span.raw_output))}
            </pre>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>
              无原始输出
            </Text>
          )}
        </div>

        <div>
          <Flex align="center" justify="space-between" style={{ marginBottom: 6 }}>
            <Text style={{ fontSize: 12, fontWeight: 500 }}>Attributes</Text>
          </Flex>
          {hasAttributes ? (
            <pre className="attributes-pre">
              {displayText(JSON.stringify(attributes, null, 2))}
            </pre>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>
              无附加属性
            </Text>
          )}
        </div>
      </div>
    </aside>
  );
}
