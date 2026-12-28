using Xunit;
using System.ComponentModel.DataAnnotations;
using HotelReservation.API.Options;

namespace HotelReservation.API.Tests.Options;

public sealed class JwtOptionsTests
{
    private static JwtOptions Valid() => new()
    {
        Issuer = "issuer",
        Audience = "audience",
        SigningKey = new string('k', 32)
    };

    private static List<ValidationResult> Validate(JwtOptions options)
    {
        var results = new List<ValidationResult>();
        Validator.TryValidateObject(options, new ValidationContext(options), results, validateAllProperties: true);
        return results;
    }

    [Fact]
    public void Validate_ValidOptions_HasNoErrors()
    {
        Assert.Empty(Validate(Valid()));
    }

    [Fact]
    public void Defaults_ExpiryAndClockSkew_AreSixtyMinutesAndThirtySeconds()
    {
        var options = new JwtOptions();

        Assert.Equal(60, options.ExpiryMinutes);
        Assert.Equal(30, options.ClockSkewSeconds);
        Assert.Equal("Jwt", JwtOptions.SectionName);
    }

    [Theory]
    [InlineData(nameof(JwtOptions.Issuer))]
    [InlineData(nameof(JwtOptions.Audience))]
    [InlineData(nameof(JwtOptions.SigningKey))]
    public void Validate_EmptyRequiredProperty_ReportsError(string property)
    {
        var options = Valid();
        typeof(JwtOptions).GetProperty(property)!.SetValue(options, string.Empty);

        var errors = Validate(options);

        Assert.Contains(errors, e => e.MemberNames.Contains(property));
    }

    [Fact]
    public void Validate_SigningKeyOfThirtyOneCharacters_ReportsError()
    {
        var options = Valid();
        options.SigningKey = new string('k', 31);

        Assert.Contains(Validate(options), e => e.MemberNames.Contains(nameof(JwtOptions.SigningKey)));
    }

    [Theory]
    [InlineData(1, true)]
    [InlineData(1440, true)]
    [InlineData(0, false)]
    [InlineData(1441, false)]
    public void Validate_ExpiryMinutesBoundaries_AcceptsOnlyRange(int minutes, bool valid)
    {
        var options = Valid();
        options.ExpiryMinutes = minutes;

        Assert.Equal(valid, Validate(options).Count == 0);
    }

    [Theory]
    [InlineData(0, true)]
    [InlineData(3600, true)]
    [InlineData(-1, false)]
    [InlineData(3601, false)]
    public void Validate_ClockSkewBoundaries_AcceptsOnlyRange(int seconds, bool valid)
    {
        var options = Valid();
        options.ClockSkewSeconds = seconds;

        Assert.Equal(valid, Validate(options).Count == 0);
    }
}
