import { writeSync } from "node:fs";
import { parentPort } from "node:worker_threads";

let timer;
parentPort.on("message", (deadline) => {
  clearTimeout(timer);
  if (deadline !== null) {
    timer = setTimeout(() => {
      writeSync(2, `${deadline.message}\n`);
      process.kill(process.pid, "SIGKILL");
    }, Math.max(0, deadline.at - performance.now()));
  }
});
