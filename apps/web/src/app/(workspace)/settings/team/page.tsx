import { redirect } from "next/navigation";

/**
 * 团队与角色旧深链（CF-158 / CF-202）。
 *
 * 设置页改为标签页后保留该路由，统一重定向到设置页并激活对应标签。
 */
export default function TeamPage() {
  redirect("/settings?tab=team");
}
