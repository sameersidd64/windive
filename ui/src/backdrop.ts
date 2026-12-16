import { desktop } from "./bridge";

/** A picture of the desktop behind this window: live, or one still frame when
 *  WinDive may appear in recordings (a live picture would then contain itself). */
export class Backdrop {
  video = document.createElement("video");
  bounds = { x: 0, y: 0, width: 1, height: 1 };
  fresh = false;
  ready = false;
  private stream: MediaStream | null = null;
  private turn = 0;

  constructor(private fps: number) {
    this.video.muted = true;
    this.video.playsInline = true;
  }

  async start(still = false): Promise<void> {
    this.stop();
    const turn = ++this.turn;
    try {
      const source = await desktop.source();
      this.bounds = source.bounds;
      const video = {
        mandatory: {
          chromeMediaSource: "desktop",
          chromeMediaSourceId: source.id,
          maxWidth: 1600,
          maxHeight: 1000,
          maxFrameRate: this.fps,
        },
      };
      const stream = source.picture
        ? await this.sample(source.picture)
        : await navigator.mediaDevices.getUserMedia({ audio: false, video } as unknown as MediaStreamConstraints);
      if (turn !== this.turn) {
        for (const t of stream.getTracks()) t.stop();
        return;
      }
      this.stream = stream;
      this.video.srcObject = stream;
      const first = new Promise<void>((done) => this.video.requestVideoFrameCallback(() => done()));
      void this.video.play();
      await Promise.race([first, new Promise((_, no) => setTimeout(() => no(new Error("no frame")), 1500))]);
      this.ready = this.fresh = true;
      if (still || !source.live) {
        this.video.pause();
        for (const t of stream.getTracks()) t.stop();
        return;
      }
      const next = () => {
        if (turn !== this.turn) return;
        this.fresh = true;
        this.video.requestVideoFrameCallback(next);
      };
      this.video.requestVideoFrameCallback(next);
    } catch {
      this.ready = false; // the glass falls back to a solid panel
    }
  }

  /** A picture instead of the desktop, for scripts/shots.cjs. */
  private async sample(url: string): Promise<MediaStream> {
    const image = new Image();
    image.src = url;
    await image.decode();
    const c = document.createElement("canvas");
    c.width = image.naturalWidth;
    c.height = image.naturalHeight;
    const g = c.getContext("2d")!;
    const paint = () => g.drawImage(image, 0, 0);
    paint();
    setInterval(paint, 200);
    return c.captureStream(10);
  }

  stop(): void {
    this.turn++;
    for (const t of this.stream?.getTracks() ?? []) t.stop();
    this.stream = null;
  }
}
