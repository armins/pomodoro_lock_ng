# TODO if hookshot is available

Hookshot can send the reminder, and your existing account receives it. When I said “invite a separate account,” I was describing the setup where the timer logs in to Matrix itself. With Hookshot, invite **the existing Hookshot bot** to your reminder room. [Hookshot inbound webhooks](https://matrix-org.github.io/matrix-hookshot/latest/setup/webhooks.html#inbound-webhooks)

1. **In Matrix**, invite your server’s Hookshot bot to the room. Give it permission to send room state events (usually **Moderator**), then send `!hookshot webhook pomodoro` in the room. Hookshot will give you a private webhook URL. Anyone with that URL can post through it, so keep it private. [Hookshot setup instructions](https://matrix-org.github.io/matrix-hookshot/latest/setup/webhooks.html#inbound-webhooks)

2. **On your Ubuntu desktop**, run this to open the timer’s hook in an editor:

   ```sh
   hook="${XDG_CONFIG_HOME:-$HOME/.config}/pomodoro-lock/break-finished"
   install -d -m 700 "$(dirname "$hook")"
   nano "$hook"
   ```

   Put these lines in the file, replacing the placeholder with your webhook URL:

   ```sh
   #!/bin/sh
   exec curl --fail --silent --show-error --max-time 10 \
       --data-urlencode "text=$1" \
       'PASTE_YOUR_HOOKSHOT_URL_HERE'
   ```

3. **On your phone**, set the room’s notifications to **All messages**. Then run this on Ubuntu to check delivery:

   ```sh
   chmod 700 "$hook"
   "$hook" "Test break reminder"
   ```

The timer will use the hook on the next completed break without a restart. If the test appears in the room but your phone stays silent, check whether your Matrix client suppresses **bot notices**. Hookshot sends that message type by default. [Hookshot message handling](https://github.com/matrix-org/matrix-hookshot/blob/main/src/Connections/GenericHook.ts)