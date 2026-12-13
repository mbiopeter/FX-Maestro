"""A read-only socket widget. The EA credential never reaches the browser."""


def render_stream(st, stream):
    if not stream:
        return
    if not stream.ws_port:
        st.caption("Market event display unavailable · check Controls")
        return
    # Only an integer and a server-generated URL-safe nonce are interpolated.
    st.html("""
    <div id="fx-stream" style="font: 12px monospace; font-variant-numeric:tabular-nums">
      Connecting to the local market feed…
    </div>
    <script>
    (() => {
      const label = document.getElementById("fx-stream");
      if (!label) return;
      let socket, retry, delay = 500;
      const open = () => {
        if (!label.isConnected) return;
        socket = new WebSocket("ws://127.0.0.1:PORT/KEY");
        socket.onmessage = ({data}) => {
          delay = 500;
          const s = JSON.parse(data);
          const source = s.healthy ? "STREAM" : s.fallback ? "POLLING" : "AWAITING STREAM";
          label.textContent = [source, s.healthy ? s.event : "Waiting for fresh ticks",
            "Open " + (s.positions ?? "—"), "Transactions " + s.transactions, "Checks " + s.checks,
            "Scans " + s.scans, "Gaps " + s.gaps].join("  ·  ");
        };
        socket.onclose = () => {
          if (!label.isConnected) return;
          label.textContent = "Market display disconnected · reconnecting…";
          retry = setTimeout(open, delay);
          delay = Math.min(15000, delay * 2);
        };
      };
      const cleanup = setInterval(() => {
        if (!label.isConnected) {
          clearInterval(cleanup);
          clearTimeout(retry);
          if (socket) socket.close();
        }
      }, 1000);
      open();
    })();
    </script>
    """.replace("PORT/KEY", f"{stream.ws_port}/{stream.viewer_key}"), unsafe_allow_javascript=True)
