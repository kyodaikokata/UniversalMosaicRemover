using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

internal sealed record ReleaseUpdate(string Tag, Uri Download);

internal static class ReleaseChecker
{
    const string Repo = "kyodaikokata/UniversalMosaicRemover";
    static readonly HttpClient Client = new() { Timeout = TimeSpan.FromSeconds(6), MaxResponseContentBufferSize = 1024 * 1024 };

    internal static async Task<ReleaseUpdate?> CheckAsync(Version current, CancellationToken cancellation)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, $"https://api.github.com/repos/{Repo}/releases/latest");
        request.Headers.UserAgent.ParseAdd($"UniversalMosaicRemover/{current.ToString(3)}");
        request.Headers.Accept.ParseAdd("application/vnd.github+json");
        try
        {
            using var response = await Client.SendAsync(request, cancellation).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) return null;
            using var doc = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(cancellation).ConfigureAwait(false));
            return Parse(doc.RootElement, current);
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or JsonException)
        {
            return null;
        }
    }

    internal static ReleaseUpdate? Parse(JsonElement release, Version current)
    {
        if (release.ValueKind != JsonValueKind.Object ||
            !release.TryGetProperty("draft", out var draft) || draft.ValueKind != JsonValueKind.False ||
            !release.TryGetProperty("prerelease", out var preview) || preview.ValueKind != JsonValueKind.False ||
            !release.TryGetProperty("tag_name", out var value) || value.ValueKind != JsonValueKind.String) return null;
        var tag = value.GetString()!;
        if (!Regex.IsMatch(tag, @"\Av?[0-9]+\.[0-9]+\.[0-9]+\z", RegexOptions.CultureInvariant) ||
            !Version.TryParse(tag.TrimStart('v'), out var latest) ||
            latest <= new Version(current.Major, current.Minor, Math.Max(0, current.Build))) return null;

        string zip = $"UniversalMosaicRemover-v{latest}-win-x64.zip";
        var page = new Uri($"https://github.com/{Repo}/releases/tag/{tag}");
        if (release.TryGetProperty("assets", out var assets) && assets.ValueKind == JsonValueKind.Array)
        {
            foreach (var asset in assets.EnumerateArray())
                if (asset.ValueKind == JsonValueKind.Object && asset.TryGetProperty("name", out var name) &&
                    name.ValueKind == JsonValueKind.String && name.GetString() == zip)
                    return new(tag, new Uri($"https://github.com/{Repo}/releases/download/{tag}/{zip}"));
        }
        return new(tag, page);
    }
}
