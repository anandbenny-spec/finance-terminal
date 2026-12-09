// The installed app's 512 px icon (app/manifest.ts): the site icon's square.
import { renderIcon } from "@/lib/og/icon";

export async function GET() {
  return renderIcon(512);
}
