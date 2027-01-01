# Connect your YouTube channel

Google wants to know which program asks for your comments. So you register your own copy once. It costs nothing and takes
about ten minutes. Reading and answering comments needs a Google account that has a YouTube channel.

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project, for example `comment-agent`.
2. Open the [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) in that project and choose **Enable**.
3. Open [Google Auth platform](https://console.cloud.google.com/auth/overview) and choose **Get started**. Give the app a name and your
   email address. Under **Audience**:
   - Choose **Personal** if Google offers it and the channel belongs to the same account as the project. Nobody else can then use it, and
     there is no warning when you sign in. The choice cannot be changed later.
   - Otherwise choose **External**, and after creating it **Publish app**. Google shows a warning when you sign in, because it has not
     looked at your app. In the state "Testing", Google ends your login after seven days.
4. Under **Clients**, choose **Create client**, then the type **Desktop app**. Download the JSON file.
5. Save it as `private/youtube-client.json` in the folder of this program. Git ignores that folder. Never show the file to anybody.
6. Start the program:

   ```
   uv run python -m comment_agent --youtube
   ```

   Add `--claude` if you want drafts from Claude, which cost money. Without it, you write the replies yourself.

   Your browser opens. If Google asks for an account or a channel, choose the channel whose comments you want to answer.

The login is kept in `private/youtube-token.json`. To remove it, delete the file and take the permission back on
[Google's page for connected apps](https://security.google.com/settings/security/permissions).

## Limits

- Google allows 10,000 points per day. Reading a page of up to 100 comments costs one point, and a comment with more than a few replies
  one more. Sending a reply costs 50.
- The comments of unlisted videos are included. Comments YouTube holds back for review and comments on posts are not.
