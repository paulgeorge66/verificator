module lane_hold (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ready,
    output reg        valid,
    output reg [7:0]  data
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid <= 1'b0;
            data  <= 8'h00;
        end else if (ready) begin
            valid <= 1'b0;
            data  <= data + 8'h01;
        end else begin
            valid <= 1'b1;
            data  <= data + 8'h01;
        end
    end
endmodule

module status_flag (
    input  wire clk,
    input  wire rst_n,
    output reg  healthy
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) healthy <= 1'b0;
        else healthy <= 1'b1;
    end
endmodule

module bus_top (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ready,
    output wire       valid,
    output wire [7:0] data,
    output wire       healthy
);
    lane_hold u_lane (
        .clk(clk),
        .rst_n(rst_n),
        .ready(ready),
        .valid(valid),
        .data(data)
    );

    status_flag u_status (
        .clk(clk),
        .rst_n(rst_n),
        .healthy(healthy)
    );
endmodule
