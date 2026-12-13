using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace CloneHeroAP;

public enum BadgeCorner { BottomLeft, BottomRight, TopLeft, TopRight, Hidden }

/// <summary>
/// A small permanent label in a corner of the screen: shows the mod is loaded, and whether the Archipelago client is
/// connected (green dot) or not (gray dot).
/// </summary>
internal class Badge
{
    static readonly Color Connected = new(0.45f, 0.85f, 0.45f);
    static readonly Color NotConnected = new(0.55f, 0.55f, 0.55f);
    static readonly Color Offline = new(1f, 0.84f, 0.42f);

    readonly BadgeCorner corner;
    GameObject root;
    RectTransform panelRect;
    Image dot;
    TextMeshProUGUI label;
    string shown;
    GameObject effectsPanel;
    RectTransform effectsRect;
    TextMeshProUGUI effectsLabel;
    string effectsShown = "";

    public Badge(BadgeCorner corner) => this.corner = corner;

    /// <summary>Updates the badge from the client's status (null: the client isn't running).</summary>
    public void Show(ClientStatus status, string effectLines = "")
    {
        if (corner == BadgeCorner.Hidden || (root == null && !Build()))
            return;

        ShowEffects(effectLines ?? "");

        string text;
        bool connected = status is { Connected: true };

        if (connected)
        {
            text = $"Archipelago  <color=#d0d0d0>{Safe(status.Slot)}</color>";
            if (!string.IsNullOrEmpty(status.Detail))
                text += $"  <color=#a0a0a0>{Safe(status.Detail)}</color>";
        }
        else if (status != null && (!string.IsNullOrEmpty(status.SongsDir) || status.Songs != null))
        {
            // The server can't be reached but the slot's songs stay: the client confirms only the last song played
            // meanwhile once it's back (the game only reports its last play)
            text = "Archipelago  <color=#ffd66b>offline: reconnect soon, only your last song will count</color>";
        }
        else
        {
            text = status == null ? "Archipelago  <color=#a0a0a0>client not running</color>"
                                  : "Archipelago  <color=#a0a0a0>client not connected</color>";
        }

        if (text == shown) return;
        shown = text;

        dot.color = connected ? Connected : status != null && (!string.IsNullOrEmpty(status.SongsDir) || status.Songs != null) ? Offline : NotConnected;
        label.text = text;
        var size = label.GetPreferredValues(text);
        panelRect.sizeDelta = new Vector2(size.x + 38, 30);
    }

    /// <summary>Active traps and gifts, one per line, just under the badge.</summary>
    void ShowEffects(string lines)
    {
        if (lines == effectsShown) return;
        effectsShown = lines;
        effectsPanel.SetActive(lines.Length > 0);
        if (lines.Length == 0) return;

        effectsLabel.text = lines;
        var size = effectsLabel.GetPreferredValues(lines);
        effectsRect.sizeDelta = new Vector2(size.x + 24, size.y + 10);
    }

    static string Safe(string text) => (text ?? "").Replace("<", "<​");

    bool Build()
    {
        var font = Game.Font;
        if (font == null) return false;

        root = new GameObject("CloneHeroAP Badge");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var canvas = root.AddComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder = 31999;
        var scaler = root.AddComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1920, 1080);

        var anchor = corner switch
        {
            BadgeCorner.BottomRight => new Vector2(1, 0),
            BadgeCorner.TopLeft => new Vector2(0, 1),
            BadgeCorner.TopRight => new Vector2(1, 1),
            _ => new Vector2(0, 0),
        };
        // Bottom corners sit above the main menu's player panels ("Press Start"), which fill the bottom ~110px.
        var margin = new Vector2(anchor.x == 0 ? 12 : -12, anchor.y == 0 ? 122 : -12);

        var panel = new GameObject("Panel");
        panel.transform.SetParent(root.transform, false);
        panel.AddComponent<Image>().color = new Color(0f, 0f, 0f, 0.55f);
        panelRect = panel.transform.Cast<RectTransform>();
        panelRect.anchorMin = panelRect.anchorMax = panelRect.pivot = anchor;
        panelRect.anchoredPosition = margin;

        var dotObject = new GameObject("Dot");
        dotObject.transform.SetParent(panel.transform, false);
        dot = dotObject.AddComponent<Image>();
        var dotRect = dotObject.transform.Cast<RectTransform>();
        dotRect.anchorMin = dotRect.anchorMax = new Vector2(0, 0.5f);
        dotRect.pivot = new Vector2(0, 0.5f);
        dotRect.anchoredPosition = new Vector2(10, 0);
        dotRect.sizeDelta = new Vector2(10, 10);

        var textObject = new GameObject("Text");
        textObject.transform.SetParent(panel.transform, false);
        label = textObject.AddComponent<TextMeshProUGUI>();
        label.font = font;
        label.fontSize = 18;
        label.color = Color.white;
        label.alignment = TextAlignmentOptions.MidlineLeft;
        label.richText = true;
        label.enableWordWrapping = false;
        var textRect = textObject.transform.Cast<RectTransform>();
        textRect.anchorMin = Vector2.zero;
        textRect.anchorMax = Vector2.one;
        textRect.offsetMin = new Vector2(28, 0);
        textRect.offsetMax = new Vector2(-8, 0);

        // Active traps and gifts: a panel just under the badge, growing down
        effectsPanel = new GameObject("Effects");
        effectsPanel.transform.SetParent(root.transform, false);
        effectsPanel.AddComponent<Image>().color = new Color(0f, 0f, 0f, 0.55f);
        effectsRect = effectsPanel.transform.Cast<RectTransform>();
        effectsRect.anchorMin = effectsRect.anchorMax = anchor;
        effectsRect.pivot = new Vector2(anchor.x, 1);
        effectsRect.anchoredPosition = new Vector2(margin.x, anchor.y == 0 ? margin.y - 4 : margin.y - 34);

        var effectsText = new GameObject("Text");
        effectsText.transform.SetParent(effectsPanel.transform, false);
        effectsLabel = effectsText.AddComponent<TextMeshProUGUI>();
        effectsLabel.font = font;
        effectsLabel.fontSize = 18;
        effectsLabel.color = Color.white;
        effectsLabel.alignment = anchor.x == 0 ? TextAlignmentOptions.TopLeft : TextAlignmentOptions.TopRight;
        effectsLabel.richText = true;
        effectsLabel.enableWordWrapping = false;
        var effectsTextRect = effectsText.transform.Cast<RectTransform>();
        effectsTextRect.anchorMin = Vector2.zero;
        effectsTextRect.anchorMax = Vector2.one;
        effectsTextRect.offsetMin = new Vector2(12, 5);
        effectsTextRect.offsetMax = new Vector2(-12, -5);
        effectsPanel.SetActive(false);
        return true;
    }
}

/// <summary>client_status.json, written by the client every couple of seconds.</summary>
internal class ClientStatus
{
    public bool Connected;
    public string Slot;
    public string Detail;
    public string SongsDir;  // the Archipelago Songs folder while you're playing a slot, else null
    public List<string> Songs;  // AP mode (hiding, see Hider): paths of the songs to show; null: not AP mode
    public Dictionary<string, List<int[]>> Scores;  // song path -> score rows (see ApScores), null: none sent
    public string ScoresKey;  // the links in it that should show (null: all of them)
}
