import checkBold from "@phosphor-icons/core/bold/check-bold.svg";
import downBold from "@phosphor-icons/core/bold/arrow-down-bold.svg";
import closeBold from "@phosphor-icons/core/bold/x-bold.svg";
import codeBold from "@phosphor-icons/core/bold/code-bold.svg";
import githubBold from "@phosphor-icons/core/bold/github-logo-bold.svg";
import letterBold from "@phosphor-icons/core/bold/envelope-simple-bold.svg";
import linkedinBold from "@phosphor-icons/core/bold/linkedin-logo-bold.svg";
import listBold from "@phosphor-icons/core/bold/list-checks-bold.svg";
import moonBold from "@phosphor-icons/core/bold/moon-bold.svg";
import pauseBold from "@phosphor-icons/core/bold/pause-bold.svg";
import playBold from "@phosphor-icons/core/bold/play-bold.svg";
import searchBold from "@phosphor-icons/core/bold/magnifying-glass-bold.svg";
import sunBold from "@phosphor-icons/core/bold/sun-bold.svg";
import tableBold from "@phosphor-icons/core/bold/table-bold.svg";
import warningBold from "@phosphor-icons/core/bold/warning-bold.svg";
import letter from "@phosphor-icons/core/regular/envelope-simple.svg";
import linkedin from "@phosphor-icons/core/regular/linkedin-logo.svg";

export const icons = {
  check: { bold: checkBold },
  down: { bold: downBold },
  close: { bold: closeBold },
  code: { bold: codeBold },
  github: { bold: githubBold },
  letter: { bold: letterBold, regular: letter },
  linkedin: { bold: linkedinBold, regular: linkedin },
  list: { bold: listBold },
  moon: { bold: moonBold },
  pause: { bold: pauseBold },
  play: { bold: playBold },
  search: { bold: searchBold },
  sun: { bold: sunBold },
  table: { bold: tableBold },
  warning: { bold: warningBold },
};

export type IconName = keyof typeof icons;
