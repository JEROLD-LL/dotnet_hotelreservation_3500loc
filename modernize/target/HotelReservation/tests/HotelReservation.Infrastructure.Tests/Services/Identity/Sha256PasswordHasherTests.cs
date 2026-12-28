using HotelReservation.Infrastructure.Services.Identity;
using Xunit;

namespace HotelReservation.Infrastructure.Tests.Services.Identity;

public sealed class Sha256PasswordHasherTests
{
    private readonly Sha256PasswordHasher _hasher = new();

    [Theory]
    [InlineData("", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")]
    [InlineData("abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")]
    [InlineData("password", "5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8")]
    public void HashPassword_KnownInput_ReturnsLowercaseSha256Hex(string password, string expected)
    {
        Assert.Equal(expected, _hasher.HashPassword(password));
    }

    [Fact]
    public void HashPassword_SameInputTwice_IsDeterministic()
    {
        Assert.Equal(_hasher.HashPassword("secret"), _hasher.HashPassword("secret"));
    }

    [Fact]
    public void HashPassword_NonAsciiInput_UsesUtf8AndReturns64LowercaseHexChars()
    {
        var hash = _hasher.HashPassword("pässwörd✓");

        Assert.Equal(64, hash.Length);
        Assert.Equal(hash.ToLowerInvariant(), hash);
    }

    [Fact]
    public void HashPassword_DifferentCase_ProducesDifferentHash()
    {
        Assert.NotEqual(_hasher.HashPassword("Secret"), _hasher.HashPassword("secret"));
    }

    [Fact]
    public void HashPassword_Null_Throws()
    {
        Assert.Throws<ArgumentNullException>(() => _hasher.HashPassword(null!));
    }
}
