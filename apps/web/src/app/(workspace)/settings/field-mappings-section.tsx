"use client";

import type { ApiClient, FieldMappingEntry, FieldMappingProfile } from "@clientflow/api-client";
import { useEffect, useId, useState } from "react";

import { LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice, IntegrationLoadError } from "@/components/integration-error-notice";

import { CRM_MAPPING_KIND_LABELS } from "./integration-format";

type LoadStatus = "loading" | "loaded" | "error";

interface MappingState {
  status: LoadStatus;
  profile: FieldMappingProfile | null;
  error: unknown;
}

const INITIAL_STATE: MappingState = { status: "loading", profile: null, error: null };

export interface FieldMappingsSectionProps {
  client: ApiClient;
}

interface MappingTableProps {
  title: string;
  entries: readonly FieldMappingEntry[];
  emptyText: string;
}

function MappingTable({ title, entries, emptyText }: MappingTableProps) {
  return (
    <div className="integration-mapping-group">
      <h3>{title}</h3>
      {entries.length === 0 ? (
        <p className="detail-empty">{emptyText}</p>
      ) : (
        <div className="table-scroll">
          <table className="integration-mapping-table">
            <thead>
              <tr>
                <th scope="col">源字段</th>
                <th scope="col">CRM 目标字段</th>
                <th scope="col">类别</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={`${entry.source_field}->${entry.target_field}`}>
                  <td>
                    <code>{entry.source_field}</code>
                  </td>
                  <td>
                    <code>{entry.target_field}</code>
                  </td>
                  <td>{CRM_MAPPING_KIND_LABELS[entry.kind]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/**
 * CRM 字段映射区块（CF-077）：只读展示当前映射与版本。
 *
 * 没有编辑入口：映射变更需要后端发布新版本。前端只按版本号读取配置。
 */
export function FieldMappingsSection({ client }: FieldMappingsSectionProps) {
  const selectId = useId();
  const [state, setState] = useState<MappingState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const [versionLoading, setVersionLoading] = useState(false);
  const [versionError, setVersionError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    client.getFieldMappings().then(
      (profile) => {
        if (active) {
          setState({ status: "loaded", profile, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", profile: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, reloadToken]);

  function reload() {
    setState((current) => ({ ...current, status: "loading", error: null }));
    setReloadToken((token) => token + 1);
  }

  async function selectVersion(version: string) {
    setVersionLoading(true);
    setVersionError(null);
    try {
      const profile = await client.getFieldMappingVersion(version);
      setState({ status: "loaded", profile, error: null });
    } catch (cause) {
      setVersionError(cause);
    } finally {
      setVersionLoading(false);
    }
  }

  const profile = state.profile;

  return (
    <section className="integration-section" aria-labelledby="field-mappings-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="field-mappings-heading">CRM 字段映射</h2>
          <p>只读展示当前生效的字段映射与版本。映射变更需要后端发布新版本，本页不提供编辑。</p>
        </div>
      </header>

      {state.status === "loading" ? <LoadingState label="正在加载字段映射…" /> : null}
      {state.status === "error" ? <IntegrationLoadError error={state.error} onRetry={reload} /> : null}

      {state.status === "loaded" && profile ? (
        <>
          <div className="integration-mapping-meta">
            <span className="badge badge-version">版本 {profile.version}</span>
            {profile.is_default ? <span className="badge badge-health-verified">默认版本</span> : null}
            <span className="integration-mapping-name">{profile.name}</span>
          </div>

          {profile.available_versions.length > 1 ? (
            <label className="filter-field integration-version-select" htmlFor={selectId}>
              查看版本
              <select
                id={selectId}
                value={profile.version}
                onChange={(event) => void selectVersion(event.target.value)}
                disabled={versionLoading}
              >
                {profile.available_versions.map((version) => (
                  <option key={version} value={version}>
                    {version}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          {versionError ? (
            <IntegrationErrorNotice
              error={versionError}
              context="load"
              onRetry={() => void selectVersion(profile.version)}
            />
          ) : null}

          <MappingTable
            title="标准字段"
            entries={profile.fields}
            emptyText="当前版本没有标准字段映射。"
          />
          <MappingTable
            title="自定义字段"
            entries={profile.custom_fields}
            emptyText="当前版本没有自定义字段映射。"
          />
        </>
      ) : null}
    </section>
  );
}
