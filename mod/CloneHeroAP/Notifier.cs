using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace CloneHeroAP;

/// <summary>A small panel showing the latest few messages, each for a few seconds: just above the far end of the
/// highway during a song (clear of the lyrics at the top), at the top of the screen elsewhere.</summary>
internal class Notifier
{
    const float Seconds = 5f;
    const int MaxLines = 4;

    readonly List<(string text, float until)> lines = new();
    readonly Queue<(string text, string color)> waiting = new();
    GameObject panel;
    RectTransform panelRect;
    Canvas canvas;
    float nextPlace;
    string lastPlace;
    TextMeshProUGUI label;
    string shown = "";
    float now;

    public void Show(string text, string color = null)
    {
        Plugin.L.LogInfo($"Notification: {text}");
        waiting.Enqueue((text, color));
    }

    public void Tick(float time)
    {
        now = time;

        if (panel == null && waiting.Count > 0 && !Build())
            return;  // no font yet (the game is still starting): keep the messages for later

        while (waiting.Count > 0)
        {
            var (text, color) = waiting.Dequeue();
            var safe = text.Replace("<", "<\u200B");  // no rich-text injection from item or player names
            lines.Add((color != null ? $"<color={color}>{safe}</color>" : safe, now + Seconds));
        }

        lines.RemoveAll(l => l.until <= now);

        while (lines.Count > MaxLines)
            lines.RemoveAt(0);

        var text2 = string.Join("\n", lines.Select(l => l.text));

        if (panel != null && text2.Length > 0 && now >= nextPlace)
        {
            nextPlace = now + 0.5f;
            Place();
        }

        if (panel == null || text2 == shown)
            return;

        shown = text2;
        panel.SetActive(text2.Length > 0);

        if (text2.Length > 0)
        {
            label.text = text2;
            var size = label.GetPreferredValues(text2);
            panelRect.sizeDelta = new Vector2(Mathf.Min(size.x + 48, 1700), size.y + 24);
            Place();
        }
    }

    void Place()
    {
        var top = Game.HighwayTopY();  // screen pixels from the bottom, or null when no song is on
        var scale = canvas.scaleFactor > 0 ? canvas.scaleFactor : 1f;
        var where = top is float t ? $"above the highway (y {t:F0} of {Screen.height})" : "top";
        if (where != lastPlace) { lastPlace = where; Plugin.L.LogInfo($"Notifications placed: {where}"); }

        if (top is float y && y / scale + 60f + panelRect.sizeDelta.y + 24 < Screen.height / scale)
        {
            panelRect.anchorMin = panelRect.anchorMax = new Vector2(0.5f, 0f);
            panelRect.pivot = new Vector2(0.5f, 0f);
            panelRect.anchoredPosition = new Vector2(0f, y / scale + 60f);
        }
        else
        {
            panelRect.anchorMin = panelRect.anchorMax = new Vector2(0.5f, 1f);
            panelRect.pivot = new Vector2(0.5f, 1f);
            panelRect.anchoredPosition = new Vector2(0f, -36f);
        }
    }

    bool Build()
    {
        var font = Game.Font;
        if (font == null) return false;

        var root = new GameObject("CloneHeroAP Notifications");
        UnityEngine.Object.DontDestroyOnLoad(root);
        canvas = root.AddComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder = 32000;
        var scaler = root.AddComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1920, 1080);

        panel = new GameObject("Panel");
        panel.transform.SetParent(root.transform, false);
        var background = panel.AddComponent<Image>();
        background.color = new Color(0f, 0f, 0f, 0.78f);
        panelRect = panel.transform.Cast<RectTransform>();
        panelRect.anchorMin = panelRect.anchorMax = new Vector2(0.5f, 1f);
        panelRect.pivot = new Vector2(0.5f, 1f);
        panelRect.anchoredPosition = new Vector2(0f, -36f);

        var textObject = new GameObject("Text");
        textObject.transform.SetParent(panel.transform, false);
        label = textObject.AddComponent<TextMeshProUGUI>();
        label.font = font;
        label.fontSize = 30;
        label.color = Color.white;
        label.alignment = TextAlignmentOptions.Center;
        label.richText = true;
        var textRect = textObject.transform.Cast<RectTransform>();
        textRect.anchorMin = Vector2.zero;
        textRect.anchorMax = Vector2.one;
        textRect.offsetMin = new Vector2(24, 12);
        textRect.offsetMax = new Vector2(-24, -12);

        panel.SetActive(false);
        return true;
    }
}
