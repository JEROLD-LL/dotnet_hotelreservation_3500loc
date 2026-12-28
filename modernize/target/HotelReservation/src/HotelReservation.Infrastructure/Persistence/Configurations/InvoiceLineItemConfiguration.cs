// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace HotelReservation.Infrastructure.Persistence.Configurations;

/// <summary>
/// EF Core Fluent API mapping for the <see cref="InvoiceLineItem"/> entity.
/// Reproduces the legacy EF6 mapping: table "InvoiceLineItem", identity primary key, the invoice foreign key,
/// the required max-length 250 description and the quantity, unit price and amount columns.
/// </summary>
public sealed class InvoiceLineItemConfiguration : IEntityTypeConfiguration<InvoiceLineItem>
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Applies the InvoiceLineItem table mapping.
    /// </summary>
    /// <param name="builder">Entity type builder for <see cref="InvoiceLineItem"/>.</param>
    public void Configure(EntityTypeBuilder<InvoiceLineItem> builder)
    {
        // Legacy: [Table("InvoiceLineItem")]
        builder.ToTable("InvoiceLineItem");

        // Legacy: [Key] [Column("invoice_line_item_id")] [DatabaseGenerated(Identity)]
        builder.HasKey(l => l.InvoiceLineItemId);

        builder.Property(l => l.InvoiceLineItemId)
            .HasColumnName("invoice_line_item_id")
            .ValueGeneratedOnAdd();

        // Legacy: [Column("invoice_id")] + [ForeignKey("InvoiceId")] on the Invoice navigation
        builder.Property(l => l.InvoiceId)
            .HasColumnName("invoice_id");

        builder.HasOne(l => l.Invoice)
            .WithMany(i => i.LineItems)
            .HasForeignKey(l => l.InvoiceId);

        // Legacy: [Column("description")] [Required] [MaxLength(250)]
        builder.Property(l => l.Description)
            .HasColumnName("description")
            .IsRequired()
            .HasMaxLength(250);

        // Legacy: [Column("quantity")]
        builder.Property(l => l.Quantity)
            .HasColumnName("quantity");

        // Legacy: [Column("unit_price")]
        builder.Property(l => l.UnitPrice)
            .HasColumnName("unit_price")
            .HasPrecision(18, 2);

        // Legacy: [Column("amount")]
        builder.Property(l => l.Amount)
            .HasColumnName("amount")
            .HasPrecision(18, 2);
    }

    // NEW METHODS GO HERE
}
