// Russian UI translations. Keys are EXACT English source strings.
// Game item/aura/biome names and Sol's Book wiki data stay in English on purpose.

import { RU_SIM } from "./ru_sim";
import { RU_ACCOUNT_ACTIVITY } from "./ru_account_activity";
import { RU_P1 } from "./ru_part1";
import { RU_P2 } from "./ru_part2";
import { RU_P3 } from "./ru_part3";
import { RU_P4 } from "./ru_part4";
import { RU_ALERTS } from "./ru_alerts";
import { RU_P5 } from "./ru_part5";
import { RU_P6 } from "./ru_part6";
import { RU_P7 } from "./ru_part7";
import { RU_P8 } from "./ru_part8";
import { RU_PANEL } from "./ru_panel";
import { RU_CALIBRATION } from "./ru_calibration";

export const RU_EXTRA: Record<string, string> = {
    ...RU_CALIBRATION,
    ...RU_SIM,
    ...RU_ACCOUNT_ACTIVITY,
    ...RU_P1,
    ...RU_P2,
    ...RU_P3,
    ...RU_P4,
    ...RU_ALERTS,
    ...RU_P5,
    ...RU_P6,
    ...RU_P7,
    ...RU_P8,
    ...RU_PANEL,
};
