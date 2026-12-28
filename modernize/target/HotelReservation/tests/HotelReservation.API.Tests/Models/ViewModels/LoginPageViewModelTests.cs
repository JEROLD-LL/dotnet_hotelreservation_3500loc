using HotelReservation.API.Models.ViewModels;
using Xunit;

namespace HotelReservation.API.Tests.Models.ViewModels;

public sealed class LoginPageViewModelTests
{
    [Fact]
    public void ToHtml_NullErrorMessage_OmitsErrorBlock()
    {
        string html = new LoginPageViewModel(null).ToHtml();

        Assert.DoesNotContain("flash err", html);
    }

    [Fact]
    public void ToHtml_ErrorMessage_RendersErrorBlockBeforeForm()
    {
        string html = new LoginPageViewModel("Invalid credentials").ToHtml();

        int error = html.IndexOf("<div class=\"flash err\">Invalid credentials</div>", StringComparison.Ordinal);
        int form = html.IndexOf("<form method=\"post\" action=\"/login\">", StringComparison.Ordinal);
        Assert.True(error >= 0);
        Assert.True(form > error);
    }

    [Fact]
    public void ToHtml_ErrorMessageWithMarkup_IsHtmlEncoded()
    {
        string html = new LoginPageViewModel("<script>alert(1)</script> & \"x\"").ToHtml();

        Assert.DoesNotContain("<script>alert(1)</script>", html);
        Assert.Contains("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;x&quot;", html);
    }

    [Fact]
    public void ToHtml_EmptyErrorMessage_RendersEmptyErrorBlock()
    {
        string html = new LoginPageViewModel(string.Empty).ToHtml();

        Assert.Contains("<div class=\"flash err\"></div>", html);
    }

    [Fact]
    public void ToHtml_Always_ContainsFormFieldsAndDemoChips()
    {
        string html = new LoginPageViewModel(null).ToHtml();

        Assert.StartsWith("<!DOCTYPE html>", html);
        Assert.Contains("name=\"username\"", html);
        Assert.Contains("name=\"password\" type=\"password\"", html);
        Assert.Contains("data-fill-user=\"admin\"", html);
        Assert.Contains("data-fill-user=\"manager\"", html);
        Assert.Contains("data-fill-user=\"user\"", html);
        Assert.Contains("</html>", html);
    }

    [Fact]
    public void RecordEquality_SameErrorMessage_AreEqual()
    {
        Assert.Equal(new LoginPageViewModel("a"), new LoginPageViewModel("a"));
        Assert.NotEqual(new LoginPageViewModel("a"), new LoginPageViewModel(null));
    }
}
