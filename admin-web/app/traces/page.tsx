"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ApartmentOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  type TableProps,
} from "antd";

import { TraceDrawer } from "@/components/trace-drawer";
import { listTraces, type TraceRecord } from "@/lib/api";
import { formatDateTime, formatDuration } from "@/lib/format";

const PAGE_SIZE = 20;
const { Text, Title } = Typography;

export default function TracesPage() {
  const [traces, setTraces] = useState<TraceRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [activeTraceId, setActiveTraceId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    listTraces({ page, pageSize: PAGE_SIZE, keyword })
      .then((data) => {
        if (cancelled) return;
        setTraces(data.items);
        setTotal(data.total);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "加载 Trace 列表失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, keyword, reloadTick]);

  const onSearch = useCallback((value: string) => {
    setPage(1);
    setKeyword(value.trim());
  }, []);

  const columns: TableProps<TraceRecord>["columns"] = [
    {
      title: "Trace ID",
      dataIndex: "trace_id",
      width: 200,
      render: (traceId: string) => (
        <span className="trace-id-cell">
          <Text
            copyable={{ text: traceId, tooltips: ["复制 Trace ID", "已复制"] }}
            ellipsis={{ tooltip: traceId }}
            style={{ maxWidth: 156 }}
          >
            {traceId}
          </Text>
        </span>
      ),
    },
    {
      title: "Query",
      dataIndex: "query",
      ellipsis: { showTitle: false },
      render: (value: string) => (
        <Tooltip title={value || "—"} placement="topLeft">
          <Text style={{ fontSize: 13 }}>{value || "—"}</Text>
        </Tooltip>
      ),
    },
    {
      title: "Answer",
      dataIndex: "answer",
      ellipsis: { showTitle: false },
      render: (value: string) => (
        <Tooltip title={value || "—"} placement="topLeft">
          <Text type="secondary" style={{ fontSize: 13 }}>
            {value || "—"}
          </Text>
        </Tooltip>
      ),
    },
    {
      title: "信息类型",
      dataIndex: "info_type",
      width: 120,
      render: (value: string) => (
        <Tag
          color="blue"
          bordered={false}
          style={{ marginInlineEnd: 0, maxWidth: "100%" }}
        >
          <span
            style={{
              display: "inline-block",
              maxWidth: 92,
              overflow: "hidden",
              textOverflow: "ellipsis",
              verticalAlign: "bottom",
              whiteSpace: "nowrap",
            }}
          >
            {value || "—"}
          </span>
        </Tag>
      ),
    },
    {
      title: "请求时间",
      dataIndex: "request_time",
      width: 196,
      render: (value: string, record) => (
        <div className="cell-two-line">
          <span className="mono-text" style={{ fontSize: 12 }}>
            {formatDateTime(value)}
          </span>
          <span className="sub mono-text">
            {record.duration_ms !== null
              ? `耗时 ${formatDuration(record.duration_ms)}`
              : record.outcome || ""}
          </span>
        </div>
      ),
    },
    {
      title: "操作",
      key: "action",
      width: 142,
      fixed: "right",
      render: (_, record) => (
        <Button
          type="link"
          size="small"
          icon={<ApartmentOutlined />}
          onClick={() => setActiveTraceId(record.trace_id)}
          style={{ paddingInline: 0 }}
        >
          查看调用链
        </Button>
      ),
    },
  ];

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <Title level={1}>Trace 管理</Title>
          <div className="page-subtitle">
            查看问答请求记录，点击操作列进入调用链抽屉排查问题
          </div>
        </div>
        <Button
          icon={<ReloadOutlined spin={loading} />}
          onClick={() => setReloadTick((tick) => tick + 1)}
          disabled={loading}
        >
          刷新
        </Button>
      </div>

      {error && (
        <Alert
          type="error"
          showIcon
          message="加载 Trace 列表失败"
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
      )}

      <Card className="table-card" styles={{ body: { padding: 0 } }}>
        <div className="table-toolbar">
          <Input.Search
            allowClear
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            onSearch={onSearch}
            placeholder="搜索 Trace ID / 问题 / 回答 / 信息类型"
            prefix={<SearchOutlined style={{ color: "var(--admin-text-faint)" }} />}
            style={{ width: 360 }}
          />
          <Space size={8}>
            <Tag icon={<ApartmentOutlined />} bordered={false} color="blue">
              共 {total} 条 Trace
            </Tag>
            {keyword && (
              <Button
                type="link"
                size="small"
                onClick={() => {
                  setKeywordInput("");
                  setKeyword("");
                  setPage(1);
                }}
              >
                清除筛选
              </Button>
            )}
          </Space>
        </div>

        <Table<TraceRecord>
          rowKey="trace_id"
          columns={columns}
          dataSource={traces}
          loading={loading}
          tableLayout="fixed"
          scroll={{ x: 1120 }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无 Trace 数据"
              />
            ),
          }}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total,
            showSizeChanger: false,
            showTotal: (count) => `共 ${count} 条`,
            onChange: (nextPage) => setPage(nextPage),
          }}
        />
      </Card>

      <TraceDrawer
        traceId={activeTraceId}
        onClose={() => setActiveTraceId(null)}
      />
    </div>
  );
}
