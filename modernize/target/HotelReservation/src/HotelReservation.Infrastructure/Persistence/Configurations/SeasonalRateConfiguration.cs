// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace HotelReservation.Infrastructure.Persistence.Configurations;

/// <summary>
/// EF Core Fluent API mapping for the <see cref="SeasonalRate"/> entity.
/// Reproduces the legacy EF6 mapping: table "SeasonalRate", column names, the identity primary key,
/// the room type foreign key, the <c>date</c> column type for the window bounds and the default
/// decimal precision of the legacy <c>rate_multiplier</c> column (EF6 default decimal(18,2)).
/// </summary>
public sealed class SeasonalRateConfiguration : IEntityTypeConfiguration<SeasonalRate>
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Applies the SeasonalRate table mapping.
    /// </summary>
    /// <param name="builder">Entity type builder for <see cref="SeasonalRate"/>.</param>
    public void Configure(EntityTypeBuilder<SeasonalRate> builder)
    {
        // Legacy: [Table("SeasonalRate")]
        builder.ToTable("SeasonalRate");

        // Legacy: [Key] [Column("seasonal_rate_id")] [DatabaseGenerated(Identity)]
        builder.HasKey(s => s.SeasonalRateId);

        builder.Property(s => s.SeasonalRateId)
            .HasColumnName("seasonal_rate_id")
            .ValueGeneratedOnAdd();

        // Legacy: [Column("room_type_id")] + [ForeignKey("RoomTypeId")] RoomType
        builder.Property(s => s.RoomTypeId)
            .HasColumnName("room_type_id");

        builder.HasOne(s => s.RoomType)
            .WithMany()
            .HasForeignKey(s => s.RoomTypeId);

        // Legacy: [Column("start_date", TypeName = "date")]
        builder.Property(s => s.StartDate)
            .HasColumnName("start_date")
            .HasColumnType("date");

        // Legacy: [Column("end_date", TypeName = "date")]
        builder.Property(s => s.EndDate)
            .HasColumnName("end_date")
            .HasColumnType("date");

        // Legacy: [Column("rate_multiplier")]
        builder.Property(s => s.RateMultiplier)
            .HasColumnName("rate_multiplier")
            .HasPrecision(18, 2);
    }

    // NEW METHODS GO HERE
}
