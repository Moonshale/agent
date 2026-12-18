"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ReloadOutlined,
  SearchOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Avatar,
  Button,
  Card,
  Empty,
  Flex,
  Input,
  Space,
  Table,
  Tag,
  Typography,
  type TableProps,
} from "antd";

import { listUsers, type AdminUser } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useTableScrollY } from "@/lib/use-table-scroll";

const PAGE_SIZE = 20;
const { Text, Title } = Typography;

export default function UsersPage() {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const { containerRef, scrollY } = useTableScrollY([error, loading, total]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    listUsers({ page, pageSize: PAGE_SIZE, keyword })
      .then((data) => {
        if (cancelled) return;
        setUsers(data.items);
        setTotal(data.total);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "加载用户列表失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, keyword, reloadTick]);

  const onSearch = useCallback(
    (value: string) => {
      setPage(1);
      setKeyword(value.trim());
    },
    [],
  );

  const columns: TableProps<AdminUser>["columns"] = [
    {
      title: "用户名",
      dataIndex: "username",
      width: 200,
      render: (_, user) => (
        <Flex align="center" gap={10}>
          <Avatar
            size={30}
            style={{
              backgroundColor: "#eaf3fc",
              color: "#0066cc",
              fontSize: 13,
              fontWeight: 600,
            }}
          >
            {user.username.slice(0, 1).toUpperCase()}
          </Avatar>
          <Text strong style={{ fontSize: 13 }}>
            {user.username}
          </Text>
        </Flex>
      ),
    },
    {
      title: "用户 ID",
      dataIndex: "id",
      render: (id: string) => (
        <Text
          className="mono-text"
          style={{ fontSize: 12, color: "var(--admin-text-muted)" }}
          copyable={{ text: id, tooltips: ["复制用户 ID", "已复制"] }}
          ellipsis={{ tooltip: id }}
        >
          {id}
        </Text>
      ),
    },
    {
      title: "手机号",
      dataIndex: "phone",
      width: 160,
      render: (phone: string | null) =>
        phone ? (
          <Text>{phone}</Text>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: "状态",
      dataIndex: "is_active",
      width: 110,
      render: (active: boolean) =>
        active ? (
          <Tag color="success" bordered={false} style={{ marginInlineEnd: 0 }}>
            启用
          </Tag>
        ) : (
          <Tag bordered={false} style={{ marginInlineEnd: 0 }}>
            停用
          </Tag>
        ),
    },
    {
      title: "注册时间",
      dataIndex: "created_at",
      width: 220,
      render: (value: string) => (
        <Text
          className="mono-text"
          style={{ fontSize: 12, color: "var(--admin-text-muted)" }}
        >
          {formatDateTime(value)}
        </Text>
      ),
    },
  ];

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <Title level={1}>用户管理</Title>
          <div className="page-subtitle">
            查看平台注册用户、账号状态与注册时间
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
          message="加载用户列表失败"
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

      <Card
        ref={containerRef}
        className="table-card"
        styles={{ body: { padding: 0 } }}
      >
        <div className="table-toolbar">
          <Input.Search
            allowClear
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            onSearch={onSearch}
            placeholder="搜索用户名 / 手机号 / 用户 ID"
            prefix={<SearchOutlined style={{ color: "var(--admin-text-faint)" }} />}
            style={{ width: 320 }}
          />
          <Space size={8}>
            <Tag icon={<TeamOutlined />} bordered={false} color="blue">
              共 {total} 位用户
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

        <Table<AdminUser>
          rowKey="id"
          columns={columns}
          dataSource={users}
          loading={loading}
          scroll={{ x: 760, y: scrollY }}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无用户数据"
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
    </div>
  );
}
