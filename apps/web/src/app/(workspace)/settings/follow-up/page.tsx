import { redirect } from "next/navigation";

/**
 * 跟进策略旧深链（CF-162 / CF-202）。
 *
 * 设置页改为标签页后保留该路由，统一重定向到设置页并激活对应标签。
 */
export default function FollowUpPolicyPage() {
  redirect("/settings?tab=follow-up");
}
