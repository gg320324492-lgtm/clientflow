import { messages as activity } from "./activity";
import { messages as auth } from "./auth";
import { messages as automations } from "./automations";
import { messages as common } from "./common";
import { messages as commonTheme } from "./common-theme";
import { messages as editor } from "./editor";
import { messages as errors } from "./errors";
import { messages as leads } from "./leads";
import { messages as nav } from "./nav";
import { messages as overview } from "./overview";
import { messages as reviews } from "./reviews";
import { messages as settings } from "./settings";
import { messages as settingsAdmin } from "./settingsAdmin";

export const enUSMessages: Record<string, string> = {
  ...common,
  ...commonTheme,
  ...nav,
  ...auth,
  ...errors,
  ...overview,
  ...activity,
  ...automations,
  ...editor,
  ...leads,
  ...reviews,
  ...settings,
  ...settingsAdmin,
};
