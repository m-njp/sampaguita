export const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

export class Clock {
  time = 0;
  running = false;
  private last = 0;

  constructor(
    public length: number,
    private show: (time: number) => void,
    private changed: (running: boolean) => void = () => {},
  ) {}

  play() {
    if (this.time >= this.length) this.time = 0;
    if (calm.matches) return this.move(this.length);
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    this.changed(true);
    requestAnimationFrame(this.tick);
  }

  pause() {
    this.running = false;
    this.changed(false);
  }

  move(time: number) {
    this.time = Math.min(this.length, Math.max(0, time));
    this.show(this.time);
  }

  private tick = (now: number) => {
    if (!this.running) return;
    this.move(this.time + Math.min(100, now - this.last) / 1000);
    this.last = now;
    if (this.time >= this.length) this.pause();
    else requestAnimationFrame(this.tick);
  };
}
