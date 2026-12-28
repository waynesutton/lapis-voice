# Use the guide as a Threadbear Print

`docs/` is ready to become a Print. It is one page with no scripts, in light and dark, with moving faces and the fonts built in.

1. In Threadbear, turn on **Settings → General → Experiments → Prints**.
2. Start a thread in this project's folder and paste:

   > Make a Print from the `docs` folder in this project, exactly as it is. Don't rewrite the page. Call list_prints first. If a Print with the source "lapis-voice docs" exists, use update_print. Otherwise use create_print with: title "Lapis Voice", kind "doc" if a folder is accepted for it and "page" if not, summary "Install Lapis Voice, set it up and see its 14 faces.", dir set to the full path of `docs`, source "lapis-voice docs", recipe "python3 tools/build_docs.py in the project folder, then update_print with docs", and show true. Don't publish it.

3. Check the Print. To make it public, choose **Publish…** from its menu. Anyone with the link can then open it.

Threadbear publishes the page and uses `docs/og.png` as its link preview. This makes the guide a Print. The app itself runs only on a Lapis.

After changing `static/guide.html`, run `python3 tools/build_docs.py` and ask the thread to refresh the Print.
