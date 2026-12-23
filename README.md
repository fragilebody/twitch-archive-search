# Twitch Archive Search

Find old Twitch clips and chat messages for any channel, with their dates.

- **Clips:** search every clip of a channel by words in its title, sort by views or date, and jump to the clip or the moment in the VOD.
- **Chat:** search years of chat for any words, a username or both, then see the chat around any message.

It runs on your own computer and opens in your web browser. Nothing is uploaded anywhere.

**New here? Read the [step-by-step guide](GUIDE.md).**

## Download and open

Get the latest version from [Releases](../../releases):

| Computer | File |
|---|---|
| Windows | `TwitchArchiveSearch-windows-x64.zip` |
| Mac (Apple Silicon, M1 and newer) | `TwitchArchiveSearch-macos-arm64.zip` |
| Linux | `TwitchArchiveSearch-linux-x64.tar.gz` |

**Windows:** unzip it, open the `TwitchArchiveSearch` folder and double-click `TwitchArchiveSearch.exe`. A small black window opens and says the app is running, and the search page opens in your browser. Keep that window open while you use the app, and close it when you're done. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.

**Mac:** unzip it and move **Twitch Archive Search** to Applications. The app isn't signed by Apple, so the first time, right-click it and choose **Open**, then **Open** again. If macOS says the app is damaged, open Terminal and run `xattr -cr "/Applications/Twitch Archive Search.app"`. To close the app, press **Quit the app** on the Settings tab.

If the page doesn't open by itself, go to <http://127.0.0.1:48765> in your browser.

## First steps

1. **Settings tab:** the channel list starts with forsen. Add any other channel by its name or by pasting its twitch.tv link, then press **Save settings**.
2. **Download tab:** press **Start download** under **Chat logs**. You can search the days it has saved while it keeps going.
3. **For clips:** follow the steps on the Settings tab to get free Twitch app keys (about 5 minutes), paste them in, then press **Start download** under **Clips and VODs**.

### How long the first download takes

Chat comes from [logs.ivr.fi](https://logs.ivr.fi/), a free service. It sends about one day of chat every 30 to 60 seconds, so for a big channel like forsen (logged since March 2017) the first download takes many hours. That's fine:

- You can **Pause**, **Stop**, close the app or turn off the computer at any time. Press **Start download** again later and it carries on where it stopped.
- The newest days download first, so recent chat is searchable soonest.
- To download less, set **Only download chat from this day on** in Settings.
- Later, **Download again / update** only fetches the days that are new.

forsen's whole chat history takes about 4 GB on disk. Clips take much less.

## Searching

**Chat tab**
- Type words, a username, or both. Words match anywhere in a message, in any upper or lower case.
- Tick **Whole words only** so that "forsen" doesn't also find "forsenE".
- Set **From** and **To** dates to search faster.
- **Chat around this** shows the 25 messages before and after a result.
- **VOD** appears when Twitch still has the VOD for that moment.
- **Search this user on logs.ivr.fi instead** looks through one user's messages across every year right away, without downloading anything first.

Searching all of forsen's chat takes roughly a minute, depending on your computer. A search shows at most 5,000 results; narrow the dates or words to see others.

**Clips tab**
- Words must all appear in the title. Put a phrase in quotes for an exact match, like `"library of ruina"`.
- Sort by best match, most viewed, newest or oldest.

## Good to know

- Chat times are in UTC.
- Clips that were deleted from Twitch can't be found. Messages from people who opted out of logs.ivr.fi aren't there either.
- Twitch lists at most about 1,000 clips per search, so the app asks for small time windows to get all of them.
- Your data folder is shown on the Settings tab, with a button to open it. Your Twitch app keys are saved there too, so keep that folder private.
- Pair it with [TwitchDownloaderLogConverter](https://github.com/fragilebody/TwitchDownloaderLogConverter) to render the chat of a stream whose VOD chat is gone: use a result's date and time as the start time there.

## Run from source

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt
python -m tas
```

Run the tests with `python -m unittest discover -s tests`. Build the app yourself with `pip install pyinstaller` and `pyinstaller packaging/TwitchArchiveSearch.spec`. GitHub Actions builds the Windows, Mac and Linux versions on every push; download them from the run's **Artifacts**. To make a release with the apps attached, open **Releases > Draft a new release** on GitHub, type a new tag such as `v0.1.0`, and press **Publish release**. The apps are added to it about 10 minutes later.

## Credits

- [logs.ivr.fi](https://logs.ivr.fi/) for the chat logs.
- The Twitch API for clips and VODs.

This project isn't affiliated with Twitch or logs.ivr.fi.
