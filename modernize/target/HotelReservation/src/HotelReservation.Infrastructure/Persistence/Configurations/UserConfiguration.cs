// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace HotelReservation.Infrastructure.Persistence.Configurations;

/// <summary>
/// EF Core Fluent API mapping for the <see cref="User"/> entity.
/// Reproduces the legacy EF6 mapping: table "User" (no pluralization), column names and
/// the same maximum lengths as the legacy <c>[Column]</c>/<c>[MaxLength]</c> attributes.
/// The role is persisted as its enum member name (legacy <c>StatusCodec.Code(UserRole)</c>)
/// and read back with <c>Enum.Parse</c> (legacy <c>StatusCodec.ParseRole</c>).
/// </summary>
public sealed class UserConfiguration : IEntityTypeConfiguration<User>
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Applies the User table mapping.
    /// </summary>
    /// <param name="builder">Entity type builder for <see cref="User"/>.</param>
    public void Configure(EntityTypeBuilder<User> builder)
    {
        builder.ToTable("User");

        builder.HasKey(u => u.UserId);

        builder.Property(u => u.UserId)
            .HasColumnName("user_id")
            .ValueGeneratedOnAdd();

        builder.Property(u => u.Username)
            .HasColumnName("username")
            .HasMaxLength(80)
            .IsRequired();

        builder.HasIndex(u => u.Username)
            .IsUnique();

        builder.Property(u => u.PasswordHash)
            .HasColumnName("password_hash")
            .HasMaxLength(128)
            .IsRequired();

        builder.Property(u => u.DisplayName)
            .HasColumnName("display_name")
            .HasMaxLength(120)
            .IsRequired();

        builder.Property(u => u.UserRole)
            .HasColumnName("user_role")
            .HasConversion<string>()
            .HasMaxLength(32)
            .IsRequired();

        builder.Property(u => u.Active)
            .HasColumnName("active");
    }

    // NEW METHODS GO HERE
}
