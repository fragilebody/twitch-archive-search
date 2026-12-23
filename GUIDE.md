# Twitch Archive Search: a step-by-step guide

Twitch Archive Search helps you find old moments from a Twitch channel. It works for forsen and for any other channel.

- **Search chat:** find any message ever written in a channel's chat, by words, by username, or both, and see exactly when it was written.
- **Search clips:** find any clip by words in its title, and see its date, views, who clipped it and the game.
- **Go to the moment:** open the clip, or the VOD at the right time when Twitch still has it.

Everything runs on your own computer. You don't need to know anything about code.

---

## 1. Get the app

Go to the project's Releases page, <https://github.com/fragilebody/twitch-archive-search/releases>, open the newest release, and under **Assets** click the file for your computer:

| Your computer | File to get |
|---|---|
| Windows | `TwitchArchiveSearch-windows-x64.zip` |
| Mac with an M1, M2, M3 or newer chip | `TwitchArchiveSearch-macos-arm64.zip` |
| Linux | `TwitchArchiveSearch-linux-x64.tar.gz` |

## 2. Open it

**On Windows**
1. Right-click the zip file and choose **Extract All**, then **Extract**.
2. Open the `TwitchArchiveSearch` folder and double-click **TwitchArchiveSearch** (the file with the `.exe` ending).
3. If a blue box says "Windows protected your PC", click **More info**, then **Run anyway**. This happens because the app is new and not from a big company.
4. A small black window opens and says the app is running, and the search page opens in your web browser.

Keep the small black window open while you use the app. Close it when you're done.

**On a Mac**
1. Double-click the zip file to unzip it, then drag **Twitch Archive Search** into your **Applications** folder.
2. The first time only: right-click (or Control-click) the app, choose **Open**, then click **Open** again.
3. The search page opens in your web browser.

If macOS says the app "is damaged", open the **Terminal** app, paste this line and press Return, then try again:

```
xattr -cr "/Applications/Twitch Archive Search.app"
```

To close the app on a Mac, go to the **Settings** tab and press **Quit the app**.

**If the page doesn't open by itself,** type this into your browser's address bar: `http://127.0.0.1:48765`

## 3. Choose your channels

1. Click the **Settings** tab at the top.
2. Under **Channels**, forsen is already there. To add another channel, type its name (or paste its twitch.tv link) and click **Add**.
3. Click **Save settings**.

Use the **Channel** menu at the top of the page to switch between channels.

## 4. Download the chat

The app keeps its own copy of the chat so that searches are fast.

1. Click the **Download** tab.
2. Under **Chat logs**, click **Start download**.
3. The bar shows how far along it is and roughly how long is left.

**This takes a long time the first time.** For forsen, chat goes back to March 2017, and the chat website sends about one day of chat every 30 to 60 seconds, so the full download takes many hours. That's okay:

- You can search while it's downloading. The newest days come first.
- You can click **Pause**, **Stop**, close the app or turn off your computer whenever you want. Later, click **Start download** again and it carries on from where it stopped.
- When it's done, click **Download again / update** every now and then to add the newest days. That's quick.
- Want less? In **Settings**, set **Only download chat from this day on** to a date, and the app skips everything before it.

The full forsen chat takes about 4 GB of space on your computer.

## 5. Get your Twitch keys (only needed for clips)

Clips come from Twitch itself, and Twitch asks for free "app keys" first. It takes about 5 minutes and you only do it once. The same steps are on the app's **Settings** tab.

1. Go to **dev.twitch.tv/console/apps** and log in with any Twitch account. If Twitch asks you to turn on two-factor authentication, follow its steps first.
2. Click **Register Your Application**.
3. **Name:** type anything, like `my archive search 123`. It has to be a name nobody else used, so add some numbers if it's taken.
4. **OAuth Redirect URLs:** type `http://localhost` and click **Add**.
5. **Category:** choose **Other**. **Client Type:** choose **Confidential**.
6. Click **Create**.
7. Click **Manage** next to your new app.
8. Copy the **Client ID** and paste it into the **Client ID** box on the app's Settings tab.
9. Click **New Secret**, copy the secret, and paste it into the **Client Secret** box. Twitch shows the secret only once, so paste it right away.
10. Click **Save settings**.

Keep these keys private, like a password. Don't post them anywhere.

## 6. Download the clips

1. Go back to the **Download** tab.
2. Under **Clips and VODs**, click **Start download**.

This is much faster than the chat. You can pause and restart it the same way. Click **Download again / update** later to add new clips.

## 7. Search the chat

1. Click the **Chat** tab.
2. Type into one or both boxes:
   - **Words in the message:** what someone wrote, like `library of ruina`. Capital letters don't matter.
   - **Username:** only messages from that person, like `forsen`.
3. Optional: pick **From** and **To** dates. Searching a smaller time span is faster.
4. Click **Search chat**.

Each result shows the date and time, who wrote it and the message, with your words highlighted. Then you can:

- Click **Chat around this** to see the messages just before and after it, so you know what was going on.
- Click **VOD** (when it shows) to open the stream recording at that moment.

Handy options:

- **Whole words only:** tick this so that `forsen` doesn't also find `forsenE` or `forsenCD`.
- **Newest first / Oldest first:** change the order of the results.
- **Search this user on logs.ivr.fi instead:** fill in both a username and words, then click this. It searches all of that person's messages across every year straight away, even before your download has finished.

A search over all of forsen's chat takes about a minute. It shows up to 5,000 results. If you hit that limit, add more words or pick dates.

Times are shown in **UTC**, which is the same as London time in winter. US Eastern time is 5 hours behind UTC in winter and 4 in summer.

## 8. Search the clips

1. Click the **Clips** tab.
2. Type words from the clip's title. All the words have to be in the title. To find an exact phrase, put it in quotes, like `"library of ruina"`.
3. Optional: type who clipped it, or pick dates.
4. Choose how to sort: **Best match**, **Most viewed**, **Newest** or **Oldest**.
5. Click **Search clips**.

Each clip shows its picture, title, date, views, length, who clipped it and the game. Click **Watch clip**, **VOD** or **Copy link**.

## 9. If something goes wrong

| What you see | What to do |
|---|---|
| The page says the app isn't running | Open the app again (step 2), then reload the page. |
| "logs.ivr.fi doesn't keep chat logs for …" | That channel isn't saved by the chat website, so its chat can't be downloaded. Check the spelling. |
| "Twitch didn't accept your Client ID and Client Secret" | Go back to step 5 and copy both again. Make a **New Secret** if you're not sure you copied it fully. |
| Some days "didn't download" | The chat website was busy. Click **Start download** again later and it retries just those days. |
| A clip you remember isn't there | Clips deleted from Twitch can't be found. Also make sure the clip download has finished. |
| A message you remember isn't there | Check the dates, and that the chat download covers those days. People who asked the chat website to remove their messages can't be found. |

**Where is my data?** On the **Settings** tab, under **Your data**, with an **Open folder** button. To free up space, quit the app and delete that folder. Your settings and keys go with it.
